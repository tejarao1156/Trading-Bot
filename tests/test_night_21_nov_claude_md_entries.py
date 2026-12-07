"""The CLAUDE.md entries written for the night build of 20-21 Nov 2026, held to his words and to the code.

Five groups built that night (G1 page, G2 money, G3 review, G4 learn, G5 data). Each change that
ships has a dated entry, or a dated amendment to an older entry; the older text stays as the record,
as the file does everywhere. Seven corrections of the gap hunt (RULES-5, RULES-6, RULES-11,
RULES-12, RULES-7 and the 126 s sentence of the chain entry) are tested here too.

These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie
every claim about a file, a test, a constant, a pin or a rollback to the tree. Three kinds of check
need more than the text:

* The operator's words are compared with the session transcript (the JSONL of this session). The
  check finds each quotation in a message of his and compares the Eastern time. It is skipped when
  the transcript is not on this machine. Set TBOT_TRANSCRIPT to another path to use another copy.
* A claim about the code of group G1 (page) or G2 (money) waits for that group: the test is skipped
  and its reason names the group. At the join head run this file with ``-rs`` and expect no skip.
* ``test_every_group_the_night_entries_describe_is_on_this_tree`` is RED on any tree where a group
  is not joined. It is the signal that the join is incomplete.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import mmap
import os
import pathlib
import re
import subprocess
from zoneinfo import ZoneInfo

import pytest

from tests._model_layer_removed import import_if_present, removed_path, removed_test
from tests._order_sites import assert_order_sites

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(lead: str, *, section_end: str) -> str:
    """From ``lead`` to the next top-level bullet (or the section's end), flattened."""
    begin = CLAUDE.index(lead)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index(section_end, begin)
    return _flat(CLAUDE[begin:min(x for x in (after, end) if x != -1)])


def _para(lead: str) -> str:
    """From ``lead`` to the end of its paragraph (a blank line or the next top-level bullet)."""
    begin = CLAUDE.index(lead)
    stops = [x for x in (CLAUDE.find("\n\n", begin), CLAUDE.find("\n- **", begin + 1)) if x != -1]
    return _flat(CLAUDE[begin:min(stops)])


def _source(path: str) -> str:
    return (ROOT / path).read_text()


# A group's code is on this tree when its marker is. Before the join the tests that tie a claim to
# that code are skipped, with the group named; the join head must run them all.
def _joined(path: str, marker: str) -> bool:
    try:
        return marker in (ROOT / path).read_text()
    except FileNotFoundError:
        return False


JOINED = {
    "G1": _joined("src/tbot/web/static/index.html", "sellReplyBySymbol"),
    "G2": (ROOT / "src/tbot/risk/long_term_take_profit.py").exists(),
    "G3": _joined("src/tbot/learning/shadow.py", "EXIT_EARLY_GRACE_S"),
    "G4": _joined("src/tbot/learning/tier_promotion.py", "ENTRY_MATCH_TOLERANCE_S"),
    "G5": _joined("src/tbot/storage/postgres.py", "_LINK_SQLSTATES"),
}


def needs(group: str):
    return pytest.mark.skipif(not JOINED[group],
                              reason=f"{group} is not joined on this tree: run this at the join head")


# ---------------------------------------------------------------------------------------------
# The operator's words. Every quotation is a whole message of his, or a stretch of one, with the
# Eastern time of the message. The text is what the transcript holds, typos included. QUOTES maps a
# name to (the words, the Eastern time "YYYY-MM-DD HH:MM:SS"). The entries below hold the words
# character for character. The transcript check proves the words and the time.
# ---------------------------------------------------------------------------------------------
QUOTES: dict[str, tuple[str, str]] = {}


def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(
        ".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _text_of(content) -> str | None:
    if isinstance(content, str):
        return content
    # 7 Dec 2026 (removal G1): a message of his with a PDF or an image attached holds a ``document`` or ``image`` item beside its text; only
    # those two kinds are skipped, so a tool result or any other list is still not a message of his.
    if isinstance(content, list) and all(isinstance(x, dict) and x.get("type") in ("text", "document", "image") for x in content):
        texts = [x.get("text", "") for x in content if x.get("type") == "text"]
        return "\n".join(texts) if texts else None
    return None


def _message_text(record: dict) -> str | None:
    """The text of one of his messages, or None for any other record. He sends a message in one of three
    shapes: typed between turns (a `user` record), or sent while a turn runs, which the harness records as
    a `queue-operation` `enqueue` and as an `attachment` of type `queued_command`. A reader of `user`
    records alone missed two messages of 13 Oct 2026 (finding T6 of the review)."""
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


def _found_in_transcript(mm: mmap.mmap, words: str, stamp: str) -> bool:
    """True when a message of his holds ``words`` and was sent at ``stamp`` (Eastern)."""
    needle = json.dumps(words, ensure_ascii=False)[1:-1].encode()
    seen_lines: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen_lines:
            seen_lines.add(start)
            head = mm[start:start + 3000]
            is_message = (b'"type":"user"' in head or b'"type":"queue-operation"' in head
                          or b'"queued_command"' in mm[start:min(end, start + 20000)])
            if is_message:
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                text = _message_text(record)
                when = record.get("timestamp")
                if text is not None and words in text and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return True
        at = mm.find(needle, end)
    return False


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation the night entries rely on is in a message of his, at the time given. A
    paraphrase inside quote marks reached this file as his words more than once (RULES-6)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, (words, stamp) in QUOTES.items():
            if not _found_in_transcript(mm, words, stamp):
                wrong.append(name)
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


# ---------------------------------------------------------------------------------------------
# RULES-5: a cited file that is not on the tree.
# ---------------------------------------------------------------------------------------------
# Files the entries of the night name that a group adds. They are on the tree once the group joins.
NEW_IN_G1: set[str] = set()
NEW_IN_G2: set[str] = {"src/tbot/risk/long_term_take_profit.py"}


def _named(pattern: str) -> set[str]:
    return set(re.findall(pattern, CLAUDE))


def test_the_file_named_a_source_file_that_does_not_exist():
    """Six sources moved into `paper_trading` and `shadow_learning` and the Files lines still gave
    the old path (RULES-5). Every `src/` file CLAUDE.md names exists, except one a group adds."""
    named = _named(r"`(src/[A-Za-z0-9_./-]+\.(?:py|sql|html|json))`")
    assert len(named) >= 50, len(named)
    pending = (NEW_IN_G1 if not JOINED["G1"] else set()) | (NEW_IN_G2 if not JOINED["G2"] else set())
    # D12 (25 Nov 2026): the model layer's files were removed on purpose; older entries still name them.
    missing = sorted(p for p in named if not (ROOT / p).exists() and p not in pending and not removed_path(p))
    assert not missing, f"CLAUDE.md names source files that are not on the tree: {missing}"


def test_the_moved_sources_were_still_named_at_their_old_place():
    """The six files RULES-5 found, each now named at its real path and not at the old one. The old paths are
    built from two parts so that this file itself never names a moved module by its old path (the two moved-module
    guards: tests/test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved.py for the paper side and
    tests/test_a_boundary_test_kept_guarding_a_shadow_module_path_after_it_moved.py for the shadow side)."""
    for old, new in (
            ("src/tbot/compute/" + "long_term.py", "src/tbot/paper_trading/compute/long_term.py"),
            ("src/tbot/learning/" + "long_term_giveback_shadow.py",
             "src/tbot/paper_trading/learning/long_term_giveback_shadow.py"),
            ("src/tbot/learning/" + "long_term_trend_shadow.py",
             "src/tbot/paper_trading/learning/long_term_trend_shadow.py"),
            ("src/tbot/learning/" + "shadow_auto_promotion.py",
             "src/tbot/shadow_learning/learning/shadow_auto_promotion.py"),
            ("src/tbot/learning/" + "drive_earn_back.py",
             "src/tbot/shadow_learning/learning/drive_earn_back.py"),
            ):   # the sixth, model_proposed_books.py, was removed on 25 Nov 2026 (D12) with the model layer
        assert f"`{old}`" not in CLAUDE, f"CLAUDE.md still names {old}"
        assert f"`{new}`" in CLAUDE, f"CLAUDE.md does not name {new}"
        assert (ROOT / new).exists(), new


def test_the_citation_note_was_not_written():
    """Two facts a reader of an older entry needs: files under `docs/audit/` are local only, and an
    older dotted module name names the module's old place."""
    note = _para("**Two notes on citations (21 Nov 2026).**")
    for words in ("Files under `docs/audit/` are local only", "`.gitignore` excludes that folder",
                  "`src/tbot/paper_trading/` and `src/tbot/shadow_learning/`",
                  "`tbot.compute." + "long_term`", "`tbot.risk." + "long_term_exits`",
                  "names the module by its old place",
                  "`tests/test_night_21_nov_claude_md_entries.py` fails if a cited `src/` file is missing"):
        assert words in note, words


def test_a_path_the_citation_note_names_does_not_exist():
    assert (ROOT / "tests/test_night_21_nov_claude_md_entries.py").exists()
    assert (ROOT / "src/tbot/paper_trading/risk/long_term_exits.py").exists()
    assert (ROOT / ".gitignore").read_text().count("docs/audit/") >= 1


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _commit_exists(sha: str) -> bool | None:
    """True or False when git can say, None when this is not a git checkout that holds the object."""
    if _git("rev-parse", "--git-dir") is None:
        return None
    kind = _git("cat-file", "-t", sha)
    return kind == "commit" if kind is not None else None


def _sub(lead: str) -> str:
    """An italic sub-entry (two-space indent, ``*Name, date ...``) or a bullet, from ``lead`` to the
    next one of either kind, flattened."""
    begin = CLAUDE.index(lead)
    stop = re.compile(r"\n  \*[A-Z]|\n- \*\*|\n## ")
    found = stop.search(CLAUDE, begin + 1)
    return _flat(CLAUDE[begin:found.start() if found else len(CLAUDE)])


# ---------------------------------------------------------------------------------------------
# RULES-6: words in quote marks that were not what he wrote, or were dated wrong.
# ---------------------------------------------------------------------------------------------
QUOTES.update({
    "27 Oct rate limit 1": ("I wil give you rate limit", "2026-10-27 23:32:34"),
    "27 Oct rate limit 2": ("Once i gvae you you can start on it", "2026-10-27 23:32:45"),
    "28 Oct sixty a minute": ("puy 60 hitd prt min as max", "2026-10-28 01:41:22"),
    "14 Sep two losing days": (
        "If you lose 250$ two consicuktive days. Then wait for my approval to start again.",
        "2026-09-14 13:02:06"),
    "10 Nov market goes up": (
        "once the market goes up, this is the second one, when the market goes up, you are still "
        "losses, and market goes up, you have to sell it, understand this reversing, then sell it, "
        "and you can buy in the bottom right. What do you do about it?", "2026-11-10 09:08:38"),
    "10 Nov fix these": ("Can you understand this research on this and fix these?",
                         "2026-11-10 09:12:24"),
    "10 Nov declared md": (
        "What I did or what I declared.md files for the question number one, and just make this "
        "happen", "2026-11-10 09:12:24"),
    "9 Nov 16:54 last 30 days": (
        "you can send all the last 30 days records and say that something like this, right? All "
        "the data, whatever it has", "2026-11-09 16:54:53"),
    "9 Nov 17:43 rows and columns": ("you can send all the rows and columns", "2026-11-09 17:43:23"),
    "9 Nov 17:43 market data": ("And you can also give the market data, right?", "2026-11-09 17:43:23"),
    "9 Nov 17:47 maximum data": (
        "we have to provide it with maximum data, useful data as possible. I mean, we have to send "
        "Tesla how Tesla performed today, and all the gex value, how it changed, and something like "
        "minute-to-minute data", "2026-11-09 17:47:55"),
    "7 Nov learning loop": (
        "for these strategies can you look and how we can integrate learning loop for this as "
        "well. So everything has to be a different learning loop for each and everything",
        "2026-11-07 14:22:34"),
    "7 Nov improve itself": ("It has to be improve itself, right?", "2026-11-07 14:22:34"),
})

RATE_CEILING = _entry("- **Webull request-rate ceiling, 27/28 Oct 2026", section_end="## 3. The model boundary")
TREND_SHADOW = _sub("*Trend/reversal shadow, both sides, 2026-11-11 (LONG-TERM-TREND-SHADOW)")
LOSS_HALTS = _entry("- **No loss-triggered halt on paper", section_end="## 5. Learning integrity")
FULL_CONTEXT = _entry("- **Full real context in the council's own prompt (RUN-COUNCIL-NOW",
                      section_end="## 4. Risk and money" if False else "## 6. Failure and resilience")
TUNING_LOOP = _entry("- **Per-strategy parameter tuning -- propose, never apply (TRADE-LEARNING-LOOP",
                     section_end="## 6. Failure and resilience")
EARN_BACK = _entry("- **opening_drive earn-back readiness", section_end="## 6. Failure and resilience")

RULES_6_WHERE = {
    "27 Oct rate limit 1": RATE_CEILING, "27 Oct rate limit 2": RATE_CEILING,
    "28 Oct sixty a minute": RATE_CEILING, "14 Sep two losing days": LOSS_HALTS,
    "10 Nov market goes up": TREND_SHADOW, "10 Nov fix these": TREND_SHADOW,
    "10 Nov declared md": EARN_BACK, "9 Nov 16:54 last 30 days": FULL_CONTEXT,
    "9 Nov 17:43 rows and columns": FULL_CONTEXT, "9 Nov 17:43 market data": FULL_CONTEXT,
    "9 Nov 17:47 maximum data": FULL_CONTEXT, "7 Nov learning loop": TUNING_LOOP,
    "7 Nov improve itself": TUNING_LOOP,
}


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    """Each corrected quotation is in the entry that relies on it, character for character, and
    under the stamp of its message."""
    for name, entry in RULES_6_WHERE.items():
        words, stamp = QUOTES[name]
        assert _flat(words) in entry, f"{name!r} is no longer quoted exactly where it is relied on"
        hhmmss = stamp.split(" ")[1]
        assert hhmmss + " ET" in entry or hhmmss[:5] + " ET" in entry, f"{name!r}: {hhmmss} is missing"


def test_a_misquote_of_his_words_was_left_in_quote_marks():
    """The five quotations RULES-6 found, and the two found while checking them, are corrected and
    say so. The old wording may stay only as the thing that was wrong."""
    assert '"I will give you rate limit... once I give you you can start on it"' not in RATE_CEILING
    assert "*Corrected 21 Nov 2026 (RULES-6): the first version joined those two messages into " \
           "one sentence and mended their spelling inside quote marks.*" in RATE_CEILING
    assert 'earlier ask recorded in `losing_streak.py`: "if you lose $250' not in LOSS_HALTS
    assert "that `losing_streak.py` records in a cleaned wording" in LOSS_HALTS
    assert "(*Corrected 21 Nov 2026, RULES-6: the first version quoted the file's wording as his.*)" \
        in LOSS_HALTS
    assert '"can you look for these strategies and how we can integrate' not in TUNING_LOOP
    assert "Corrected 21 Nov 2026, RULES-6: the first version reordered and cut his words inside quote marks" \
        in TUNING_LOOP
    assert "declared .md files" not in EARN_BACK
    assert "corrected 21 Nov 2026, RULES-6: the first version gave no date" in EARN_BACK
    assert "corrected 21 Nov 2026, RULES-6" in TREND_SHADOW and "the operator's own words, 11 Nov 2026" \
        not in TREND_SHADOW
    assert "the operator's own words, 10 Nov 2026 (09:08:38 ET and 09:12:24 ET" in TREND_SHADOW


def test_a_paraphrase_was_still_presented_as_his_override():
    """RUN-COUNCIL-NOW quoted a docstring's paraphrase as his words of 9 Nov. It now says no message
    of his holds them, gives the words that do bear on it, and calls the override a reading."""
    for words in ('("stop bucketing and send the real trade P&L, the real GEX series and the real '
                  'decision-time readings, by name") are that file\'s own paraphrase',
                  "No message of his holds them", "**Corrected 21 Nov 2026 (RULES-6):**",
                  "That they override section 3's \"Redact before sending\" is a reading of them, not a "
                  "sentence of his"):
        assert words in FULL_CONTEXT, words
    assert "an identical, dated 9 Nov 2026 override" not in FULL_CONTEXT
    # D12 (25 Nov 2026): `daily_review_discussion.py` held the paraphrase and went with the model layer;
    # the entry keeps the correction as the record.
    assert removed_path("src/tbot/llm/daily_review_discussion.py")


# ---------------------------------------------------------------------------------------------
# RULES-11 and RULES-12: two entries that said something the live bot does not do.
# ---------------------------------------------------------------------------------------------
QUOTES["3 Nov two thousand"] = ("Make the money to 2000$ add more money", "2026-11-03 13:48:50")
FRIDAY_AMENDED = _sub("*Amended 4 Nov 2026 (the float, RULES-11; written 21 Nov 2026):*")
CAP_AMENDED = _sub("*Amended 21 Nov 2026 (the value in force, RULES-12):*")


def test_friday_mode_still_told_the_reader_to_deposit_four_thousand():
    """The $5,000 plan was replaced on 4 Nov by a ledger event that brought the book to $2,000. The
    entry says so in a dated line, in his words, and says the replacement sentence is the note's."""
    words = QUOTES["3 Nov two thousand"][0]
    assert f'On 3 Nov 2026, 13:48:50 ET, the operator wrote: "{words}"' in FRIDAY_AMENDED
    for text in ("dated 4 Nov 2026: `add`, 47,975 cents",
                 "\"operator: bring the book to $2,000 total (2026-11-03), replaces the earlier $5,000 "
                 "Friday-mode plan\"", "the $4,000 deposit was never made",
                 "`replayed 2 capital event(s): float $2000.00`",
                 "A reader who follows the deployment order above would deposit $4,000 by mistake",
                 "that the event replaces the $5,000 plan is the note's own sentence",
                 "The text above stays as the record of 19 Oct 2026", "**Not claimed:**"):
        assert text in FRIDAY_AMENDED, text
    friday = _sub("*Friday mode, 2026-10-19 (FRIDAY-MODE)")
    assert "`python -m tbot.capital add 4000 --allow-large`" in _flat(
        CLAUDE[CLAUDE.index("*Friday mode, 2026-10-19 (FRIDAY-MODE)"):CLAUDE.index("*Amended 4 Nov 2026 (the float")])
    assert friday  # the old entry is still there


def test_the_macd_rsi_fire_cap_text_and_the_live_value_disagreed():
    """CAP-REVERT said 10 on paper and prod. The paper row is 15 and the code acknowledges it."""
    from tbot import config as cfg

    assert cfg.DEFAULTS["macd_rsi_max_fires_per_day"] == 10
    default, reason = cfg.ACKNOWLEDGED_SHADOW_ROWS["macd_rsi_max_fires_per_day"]
    assert default == 15 and "18 Nov" in reason
    assert cfg.DEFAULTS["macd_rsi_mode"] == "shadow"
    from tbot.storage.config_table import BOUNDS
    assert BOUNDS["macd_rsi_max_fires_per_day"] == (1, 15)
    for text in ("The built-in default is 10 and stays 10 on prod",
                 "On paper the settings table holds a row of 15 (the bound is 1 to 15)",
                 "one of the eight shadow rows set at 14:19 ET on 18 Nov 2026",
                 "one of the ten rows of `ACKNOWLEDGED_SHADOW_ROWS` in `src/tbot/config.py`",
                 "a stale-row WARNING again", "The text above stays as the record of 27 Oct 2026"):
        assert text in CAP_AMENDED, text


# ---------------------------------------------------------------------------------------------
# The chain entry of 20 Nov: the 126 s sentence (Q20a, plan row 47).
# ---------------------------------------------------------------------------------------------
CHAIN_20 = _entry("- **Webull chain, 20 Nov 2026:", section_end="## 3. The model boundary")


def test_the_126_second_gap_was_called_a_gap_between_two_cycles():
    """The 126 s is the distance between two log lines. The old clause stays, marked wrong, and a
    dated correction follows the entry. The older pins of the 20 Nov entry test still hold."""
    assert "are NOT fixed by this build. [The clause about the 126 s is wrong. See the correction of " \
           "21 Nov 2026 at the end of this entry.]" in CHAIN_20
    assert "the 126 s gap between two cycles on 19 Nov at 11:06 ET" in CHAIN_20  # the record
    start = CHAIN_20.index("*Correction, 21 Nov 2026 (Q20a, plan row 47).*")
    correction = CHAIN_20[start:CHAIN_20.index("*Amended 21 Nov 2026", start)
                          if "*Amended 21 Nov 2026" in CHAIN_20[start:] else len(CHAIN_20)]
    for words in ("It stays here as the record of what was written on 20 Nov",
                  "the distance between two `option snapshots this read` log lines, 11:06:19 and 11:08:25",
                  "started 60 to 61 s apart (11:04:11, 11:05:11, 11:06:11, 11:07:12, 11:08:12)",
                  "The 11:07 cycle ran on time",
                  "(three timeouts in a row at 11:06:16:",
                  "a read that sends no option request writes no `option snapshots this read` line",
                  "**No cycle was late on 19 Nov:**", "the longest, 321 s, from 15:26:17",
                  "Do not cite 126 s as a measure of a late cycle",
                  "The 103.9 s read of 18 Nov at 15:03 ET stands as written"):
        assert words in correction, words
    assert start > CHAIN_20.index("`test_the_cost_cap_was_read_from_the_wrong_key`")


# ---------------------------------------------------------------------------------------------
# The entries of the night. NIGHT maps a name to the flattened text of the entry (or of the dated
# amendment). The checks over every entry (his words, files, tests, rollback commits) are at the end.
# ---------------------------------------------------------------------------------------------
QUOTES.update({
    "20 Nov 14:25:45 all the gaps": (
        "and all the gaps ou found in last 3 days add all and check later if any fixed",
        "2026-11-20 14:25:45"),
    "20 Nov 21:10:40 just do it": (
        "just do it, dont have to wait do reaseach and find all gaps", "2026-11-20 21:10:40"),
    "20 Nov 22:06:19 start implementation": ("start implementation", "2026-11-20 22:06:19"),
    "20 Nov 23:56:30 complete everything": (
        "complete evetything dont ask for muy permission once agents are free continue with "
        "remianing work", "2026-11-20 23:56:30"),
})
STANDARD = ("20 Nov 14:25:45 all the gaps", "20 Nov 21:10:40 just do it",
            "20 Nov 22:06:19 start implementation", "20 Nov 23:56:30 complete everything")
STANDARD_READINGS = (
    "**The operator's words (Eastern time, copied from the session transcript on 21 Nov 2026).**",
    "The first two messages are read as the order to find every gap and add it to the plan",
    "\"start implementation\" is read as the go for the phase B rows of "
    "`docs/PLAN-2026-11-20-EVENING-BUILD.md` only: the rows that need no word of his",
    "The bot's reply of 22:07:49 ET said so",
    "a change of a paper setting still needs his word, one setting at a time (the bot's reply of "
    "23:56:50 ET said so)",
    "No gate was skipped: tests first, an adversarial review, a fix round, an independent verifier, "
    "then the join")
NIGHT: dict[str, str] = {}
NIGHT_STANDARD: set[str] = set()   # entries that carry the standard words paragraph

MIRROR_LEAD = "- **Postgres mirror: a dead link drops the connection; a server that answered does not"
NIGHT["mirror"] = _entry(MIRROR_LEAD, section_end="## 7. Interface")
NIGHT_STANDARD.add("mirror")


def test_the_mirror_entry_said_the_link_error_rule_was_broader_than_it_is():
    """A server that answered is a live link. The entry says which errors drop the connection, and
    the constants and the status keys it names are the ones in `postgres.py`."""
    entry = NIGHT["mirror"]
    for words in ("A server that ANSWERED (a cancelled statement, disk full, a deadlock, a row too big, a "
                  "refused value) is a live link and does not drop it",
                  "`_LINK_SQLSTATES`: 08, 57P01 to 57P03, XX", "or a FATAL or PANIC severity",
                  "one WARNING per drop, and at most one drop a minute, not one per episode",
                  "a table MISSING in Postgres stays in it (the first build had hidden it: review finding D4)",
                  "`connected` means a connection is held that no statement has found dead",
                  "**The FATAL rule has no bound of its own.**",
                  "the verifier's run of 30 cycles dialled 5 times with the hold-off and 31 times without it",
                  "**Not locked to paper in code, said plainly.**",
                  "a statement the settings table makes on the mirror's connection outside `_execute`"):
        assert words in entry, words
    for stale in ("one WARNING per episode", "`connected` means the last statement worked"):
        assert stale not in entry, stale
    source = _source("src/tbot/storage/postgres.py")
    assert '_LINK_SQLSTATES = ("08", "57P01", "57P02", "57P03", "XX")' in source
    assert re.search(r"^    retry_base_s: float = 60\.0$", source, re.M)
    for key in ("last_write_age_s", "last_statement_ok", "behind_unkeyed", "behind_unkeyed_rows"):
        assert f'"{key}"' in source, key
    assert 'NO_UNIQUE_INDEX = "no unique index on"' in source


def test_the_features_row_text_was_written_as_if_the_unkeyed_hunk_were_applied():
    """The entry said hunk D5 is not applied (true on 21 Nov at wave 1). W2-PAGE P-13 (`a99d0a6c`) applied it in wave 2:
    `web/api.py` prints `behind_unkeyed_rows`. The old sentence stays as the record, with a bracket that points to a
    dated amendment, and the amendment says the hunk is applied. While `api.py` does not print the key, the entry may
    not say it is applied."""
    api = _source("src/tbot/web/api.py")
    entry = NIGHT["mirror"]
    applied = "behind_unkeyed_rows" in api
    said_applied = ("*Amended 21 Nov 2026 (wave 2, W2-PAGE P-13, `a99d0a6c`; the W2-PAGE entry in section 7).* Hunk D5 "
                    "is applied" in entry)
    assert said_applied == applied, "hunk D5 changed in api.py: the mirror entry's amendment must follow it"
    if applied:
        assert "_mirror_unkeyed_clause" in api and "`_mirror_unkeyed_clause`" in entry
        assert ("at the writing of this entry it is not applied. [Applied since 21 Nov 2026, wave 2: see the "
                "amendment at the end of this entry.]") in entry


# ---------------------------------------------------------------------------------------------
# Checks over every entry of the night.
# ---------------------------------------------------------------------------------------------
def test_a_night_entry_left_out_his_words_or_the_readings():
    """Each full entry quotes the go and the standing words, says each is a reading, and carries a
    Not claimed, a Rollback, a Files and a Tests line (the file's style)."""
    assert NIGHT_STANDARD
    for name in sorted(NIGHT_STANDARD):
        entry = NIGHT[name]
        for key in STANDARD:
            words, stamp = QUOTES[key]
            assert f'"{words}"' in entry, f"{name}: {key} is not quoted exactly"
            assert stamp.split(" ")[1] + " ET" in entry, f"{name}: {stamp} is missing"
        for text in STANDARD_READINGS:
            assert text in entry, f"{name}: {text[:60]}"
        for text in ("**Not claimed", "Rollback", "Files: `", "Tests"):
            assert text in entry, f"{name}: no {text!r}"


def test_a_night_entry_promised_profit():
    for name, entry in NIGHT.items():
        for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge"):
            assert bad not in entry.lower(), (name, bad)


def _named_paths(text: str) -> set[str]:
    return set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.[a-z]+)`", text))


# New files that a group adds, which the entries name. They are on the tree once the group joins.
G2_NEW_FILES = {
    "tests/test_bar_regular_session_follows_the_exchange_calendar.py",
    "tests/test_a_restart_counted_long_term_fills_against_r16.py",
    "tests/test_sell_lane_bounded_write_lock.py", "tests/test_manual_close_stale_request.py",
    "tests/test_an_entry_order_left_no_trace_of_the_quote_it_was_priced_from.py",
    "tests/test_a_manual_sell_left_no_trace_of_the_rules_verdict.py",
    "tests/test_the_effective_r6_line_was_not_on_the_boot_line.py",
    "src/tbot/risk/long_term_take_profit.py",
}


def test_a_night_entry_named_a_file_that_does_not_exist():
    """Every file an entry of the night names is on the tree. Files under `docs/audit/` are local
    only (the note at the top of CLAUDE.md). A file a group adds counts once that group is joined."""
    named: set[str] = set()
    for entry in NIGHT.values():
        named |= _named_paths(entry)
    assert len(named) >= 5, named
    pending = G2_NEW_FILES if not JOINED["G2"] else set()
    missing = sorted(p for p in named
                     if not (ROOT / p).exists() and p not in pending and not p.startswith("docs/audit/")
                     and not removed_path(p))   # D12 (25 Nov 2026): removed with the model layer, on purpose
    assert not missing, f"the entries of the night name files that are not on the tree: {missing}"


def test_a_night_entry_named_a_test_that_does_not_exist():
    """Each `test_...` name an entry lists is a function in a test file some entry names."""
    text = " ".join(NIGHT.values())
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", text))
    files = [ROOT / p for p in _named_paths(text) if p.startswith("tests/")]
    corpus = "\n".join(f.read_text() for f in files if f.exists())
    missing = sorted(n for n in names if f"def {n}(" not in corpus and not removed_test(n))
    if all(JOINED.values()):
        assert not missing, f"the entries name tests that no named file defines: {missing}"
    else:
        # A name in a file of a group that is not joined cannot be found yet.
        assert len(missing) < len(names), "no test the entries name exists on this tree"


def test_every_group_the_night_entries_describe_is_on_this_tree():
    """RED on any tree where a group is not joined. The entries describe the joined build; a group
    left out of the join must be said in its entry and this file edited."""
    assert JOINED == {"G1": True, "G2": True, "G3": True, "G4": True, "G5": True}, JOINED


POLITE_LEAD = "- **Polite polling, and StockTwits off (DATA-6, F-SW1, 20-21 Nov 2026).**"
NIGHT["polite"] = _entry(POLITE_LEAD, section_end="## Working practice")
NIGHT_STANDARD.add("polite")


@needs("G5")
def test_the_polite_polling_entry_named_a_constant_the_fetcher_does_not_have():
    entry = NIGHT["polite"]
    fetch = _source("src/tbot/data/fetch.py")
    for line in ("FORBIDDEN_HOLD_BASE_S = 900.0", "FORBIDDEN_HOLD_CAP_S = 86_400.0",
                 "TIER_ONE_FORBIDDEN_HOLD_S = 120.0"):
        assert re.search(rf"^{re.escape(line)}", fetch, re.M), line
    sources = _source("src/tbot/data/sources.py")
    assert "min_interval_s=6_036.0" in sources and "expected_gap_s=603600" in sources
    assert 603600 / 100 == 6036
    for words in ("`FORBIDDEN_HOLD_BASE_S`, `FORBIDDEN_HOLD_CAP_S`", "`TIER_ONE_FORBIDDEN_HOLD_S`",
                  "A held call is not asked", "It is NOT a not-due skip",
                  "38 news clusters had an `inside_evs` member",
                  "in 1 `inside_evs` was what made it two (peak confidence 0.114), and none reached a "
                  "decision or an order",
                  "a non-tier-one feed reads DEGRADED for up to 45 minutes before DEAD",
                  "reads DEAD at minute 6 where it read DEAD at minute 2 before",
                  "it is asked 8 times where it was asked 26",
                  "**Not locked to paper in code, said plainly.**",
                  "(the adopted address is logged at INFO with its query string; review finding D7, one "
                  "line, not done)"):
        assert words in entry, words
    assert "661 requests to `fool.com`" in entry and "663 full 200 answers" in entry
    assert "StockTwits was asked 472 times on 20 Nov" in entry


@needs("G5")
def test_stocktwits_was_called_off_when_the_source_list_still_asks_it():
    from tbot.data.sources import NEWS_SOURCES

    spec = next(s for s in NEWS_SOURCES if s.name == "stocktwits")
    assert spec.enabled is False
    assert spec.note.startswith("DISABLED")


NIGHT["chain_rank7"] = _para("*Amended 21 Nov 2026 (gap audit rank 7, G5 DATA; record only).*")
NIGHT["watcher_30b"] = _para("*Amended 21 Nov 2026 (row 30b, G5 DATA).*")


@needs("G5")
def test_the_warm_batches_line_was_said_to_say_lost_or_to_change_a_request():
    """The new line says "no row returned", not "lost". It sends and changes nothing. The keys and the
    format the amendment names are the ones in `webull_chain.py`."""
    entry = NIGHT["chain_rank7"]
    source = _source("src/tbot/data/webull_chain.py")
    for key in ("warm_batches_sent", "warm_batches_answered", "warm_batches_no_row", "prio_batches_sent",
                "prio_batches_no_row", "rest_asked", "rest_answered", "rest_batches_sent",
                "rest_batches_no_row", "rest_rows"):
        assert f"`{key}`" in entry, key
        assert f'"{key}": None' in source, key
    assert "webull_chain: warm batches: sent %d, answered %d, no row returned %d; priority: " in source
    for words in ("Ten new `last_cycle_stats` keys", "each is `None` until the warm pass has run",
                  "changes no order of asking, no cap, no concurrency, no retry, no timeout and no "
                  "breaker", "byte for byte as before",
                  "a timeout, an empty vendor answer and a worker that raised are not told apart, so the "
                  "line does not say \"lost\"", "(newest first: oldest first conflicts)",
                  "`test_the_warm_batches_line_matches_none_of_the_monitors_patterns`"):
        assert words in entry, words
    assert "lost" not in re.findall(r"warm batches: sent[^\"]*", source)[0]


@needs("G5")
def test_the_watcher_entry_still_said_the_bars_lane_had_no_symbol_list():
    entry = NIGHT["watcher_30b"]
    quotes = _source("src/tbot/data/webull_quotes.py")
    assert re.search(r'^SHADOW_BARS_SYMBOLS = \("TSLA",\)$', quotes, re.M)
    assert "symbol not in SHADOW_BARS_SYMBOLS" in quotes
    for words in ("The bars lane has no symbol allow-list",
                  "The lane now lists its symbols. `SHADOW_BARS_SYMBOLS` is `(\"TSLA\",)`",
                  "returns `None` before any request for any other symbol: an exact match, no case "
                  "folding, and nothing counted against the breaker",
                  "The text above stays as the record of 20 Nov",
                  "**Not locked to paper in code, said plainly:**",
                  "only `macd_rsi_watcher.py` calls this function, with \"TSLA\""):
        assert words in entry, words
    # The old sentence is still in the entry, as the record, and the old pin of the 20 Nov test holds.
    assert "a category that is not listed is not asked" in _entry(
        "- **MACD/RSI watcher, 20 Nov 2026:", section_end="## 3. The model boundary")
    callers = [p for p in (ROOT / "src").rglob("*.py")
               if "shadow_bars_fetch(" in p.read_text() and p.name not in ("webull_quotes.py",)]
    assert [p.name for p in callers] == ["macd_rsi_watcher.py"], callers


SMALL_LEAD = "- **Small fixes of the night build, 20-21 Nov 2026 (G5 DATA:"
NIGHT["small"] = _entry(SMALL_LEAD, section_end="## 3. The model boundary")
NIGHT_STANDARD.add("small")


@needs("G5")
def test_the_small_fixes_entry_named_a_rule_or_a_line_the_code_does_not_have():
    entry = NIGHT["small"]
    # The entry is the record of 20-21 Nov: it names the one-report allowance that ended on Thu 22 Oct
    # 2026. The constant is gone since R17-EVERY-REPORT (21 Nov 2026, the operator's 19:47:11 ET
    # words): the code no longer has the date, and the entry stays as history.
    from tbot.data import events as events_module
    assert not hasattr(events_module, "SAME_DAY_AUTHORISED_THROUGH")
    assert "Thu 22 Oct 2026 (`SAME_DAY_AUTHORISED_THROUGH`)" in entry
    assert dt.date(2026, 10, 22).strftime("%a") == "Thu"
    assert "def full_blackout_reason(" in _source("src/tbot/risk/r17_report.py")
    databento = _source("src/tbot/data/databento.py")
    assert "def _ledger_stamp(" in databento and "def ledger_stamp(" not in databento
    toml = _source("pyproject.toml")
    for code in ("E401", "E701", "E702", "F841", "I001", "B023"):
        assert code in toml, code
    assert "docs/research/scripts/indicator_edge.py" in toml
    for words in ("**Text only:** `same_day_cutoff` and every rule are untouched",
                  "recorded \"as the vendor read it\"",
                  "so a change to `DEFAULTS` inside `config.py` passes it by design",
                  "what each old row was typed as was not verified",
                  "RULES-1 does not change what R17 does",
                  "`5a51028a` alone conflicts with the commits on top of it"):
        assert words in entry, words
    assert "is_today: null" in entry and "date_et: null" in entry


REVIEW_LEAD = "- **End-of-day review: lots against windows, why a recorder wrote nothing"
NIGHT["review"] = _entry(REVIEW_LEAD, section_end="## 6. Failure and resilience")
NIGHT_STANDARD.add("review")
NIGHT["tuning_amendment"] = _para("*Amended 21 Nov 2026 (RULES-7, G3 REVIEW;")
NIGHT["log_pointer"] = _entry("- **Log lines that a reader parses (21 Nov 2026, a pointer).**",
                              section_end="## 3. The model boundary")
QUOTES["20 Nov 13:43:45 daily review"] = (
    "1. i want you to look at all the stratgies how it perfirmed yuesterday and make necessary "
    "enhancements to the rules 2. next you have to storage in the repo on what all gaps you found for "
    "that day and why did you take that rule what happends. it need to happen daily",
    "2026-11-20 13:43:45")


@needs("G3")
def test_the_review_entry_named_a_constant_or_a_key_the_code_does_not_have():
    from tbot.learning import shadow as learning_shadow
    from tbot.research import eod_review as er
    from tbot.storage import shadow as shadow_db

    entry = NIGHT["review"]
    assert shadow_db.EXIT_EARLY_GRACE_S == 120.0 and learning_shadow.EXIT_EARLY_GRACE_S == 120.0
    assert learning_shadow.DEFAULT_EXIT_TOLERANCE_S == 900.0
    assert learning_shadow.LATE_BOOK_GRACE_S == 4 * 3600.0
    assert shadow_db.REFUSAL_DETAIL_CHARS == 1000 and er.CLIP_LIMIT == 1000 and er.LEGACY_CLIP_LIMIT == 400
    assert hasattr(shadow_db.PredictionRow, "graded_before_hold_ended")
    assert hasattr(learning_shadow, "independent_windows")
    assert set(er.PINNED_KEYS_THE_REVIEW_MAY_TUNE) == {"opening_drive_move_threshold"}
    view = _source("src/tbot/web/trades_view.py")
    for key in ("lots", "lots_wins", "lots_losses", "lots_net"):
        assert f'"{key}"' in view, key
    words = ("a paper lot as independent only when its hold window does not overlap",
             "On 20 Nov: 8 lots, 5 windows; lots +$768.94, windows +$559.33",
             "(120 s, never before the entry: `min(120 s, the hold)`)",
             "`DEFAULT_EXIT_TOLERANCE_S` (900 s)", "(`LATE_BOOK_GRACE_S`, 4 h)",
             "**A break:** every row graded after the restart that loads this build uses the new window",
             "no reader filters on it yet",
             "**Treat the restart that loads this build as a break**",
             "`strategy_parameter_version` was not bumped",
             "set `EXIT_EARLY_GRACE_S` (defined once in `src/tbot/storage/shadow.py`",
             "`tbot.learning.shadow` re-exports it) to 900",
             "`06cebd9a` reverts clean on its own", "`6ef853f5` is the real-data fix of three items",
             "a longer cut cannot duplicate a row",
             "**Not locked to paper in code, said plainly.**",
             "so a fresh bid exactly at +15% can miss the target")
    for text in words:
        assert text in entry, text
    assert "78 of 1,845 `shadow_prediction` rows and 105 of 1,610 `long_term_prediction` rows" in entry
    words13 = QUOTES["20 Nov 13:43:45 daily review"][0]
    assert f'His request that these rows answer is of 20 Nov 2026, 13:43:45 ET: "{words13}"' in entry


@needs("G3")
def test_the_review_hunks_for_app_py_were_not_applied_when_the_entry_says_they_are():
    """The entry says hunks H4 and H5 of `app.py` are part of the build. They are applied by the
    integrator after G2. On a tree where they are not, this is skipped and says so."""
    app = _source("src/tbot/app.py")
    h4 = "note_confidence_fire" in app
    h5 = "_REFUSAL_DETAIL_CHARS = REFUSAL_DETAIL_CHARS" in app
    if not (h4 and h5):
        pytest.skip(f"hunks H4/H5 of app.py are not applied on this tree (H4 {h4}, H5 {h5})")
    assert "note_confidence_no_row" in app


def test_the_tuning_amendment_said_the_deny_list_named_every_pinned_key():
    entry = NIGHT["tuning_amendment"]
    for words in ("`deny_list()` unioned only `PROD_PINNED` and `PROD_CEILINGS`",
                  "so 25 keys of the other pin and floor dictionaries were not in it",
                  "every module-level dictionary whose name ends in `_PINNED`, plus `PROD_CEILINGS`, "
                  "`PROD_FLOORS` and `DRIVE_PROD_FLOORS`",
                  "a pin dictionary with another name is not found",
                  "`opening_drive_move_threshold` (a prod floor;",
                  "A second key, `macd_rsi_enabled`, stood on that list until W3-REVIEW (21 Nov 2026)",
                  "A test fails if the allow-list and a pin ever meet anywhere else",
                  "The old sentence contradicted itself for `macd_rsi_enabled`",
                  "The text above stays as the record of 18 Nov",
                  "Pin: `tests/test_eod_review_deny_list.py`"):
        assert words in entry, words
    old = _entry("- **Daily shadow tuning with no sample floor (SHADOW-DAILY-TUNING",
                 section_end="## 6. Failure and resilience")
    assert "its deny list names every prod-pinned and prod-ceiling key" in old   # the record stays


def test_the_log_pointer_named_a_function_the_source_does_not_have():
    entry = NIGHT["log_pointer"]
    source = _source("src/tbot/learning/shadow.py")
    assert "def format_no_row_line(" in source and "def parse_no_row_line(" in source
    assert "test_the_failure_formats_are_the_producing_codes" in entry
    assert "def test_the_failure_formats_are_the_producing_codes" in _source(
        "tests/test_eod_review_mirror_windows.py")


LEARN_LEAD = "- **Learner fixes of the 20 Nov 2026 gap hunt (G4 LEARN, built the night of 20-21 Nov)"
NIGHT["learn"] = _entry(LEARN_LEAD, section_end="## 6. Failure and resilience")
NIGHT_STANDARD.add("learn")
NIGHT["amend_tuning_loop"] = _para("*Amended 21 Nov 2026 (LEARN-3 and LEARN-5; the G4 and G3 entries at the end of this section).*")
NIGHT["amend_same_day"] = _para("*Amended 21 Nov 2026 (the break list; LEARN-3 and LEARN-5, the entries in section 5).*")


@needs("G4")
def test_the_learn_entry_named_a_constant_or_a_field_the_code_does_not_have():
    from tbot import config as cfg
    from tbot.learning import calibration, tier_promotion
    from tbot.storage import config_sync
    frozen = import_if_present("tbot.shadow_learning.rules.frozen")   # G0 of the 5 Dec 2026 removal (R-F (2)): None once the rule loop is removed

    entry = NIGHT["learn"]
    assert tier_promotion.ENTRY_MATCH_TOLERANCE_S == 2.0
    assert frozenset({"long_term"}) == tier_promotion.ORDER_PLACING_STRATEGIES
    fields = tier_promotion.EligibilitySnapshot.__dataclass_fields__
    assert "unfilled_what_if" in fields and "trade_definition" in fields
    if frozen is not None:
        assert frozen.LIVE_ENTRY_MAX_AGE_S == 300.0
    assert calibration.MANUAL_EXIT_REASON == "operator_manual"
    assert len(cfg.ACKNOWLEDGED_SHADOW_ROWS) == 10
    # D12 (25 Nov 2026): `daily_review.MIN_PANEL_ANSWERED` and `last_completed_session_day` went with the model layer.
    assert isinstance(config_sync._NAMED_ONCE, set)
    for words in ("(the same contract at the same instant, within 2 s; `fill` joined to `order_events`",
                  "**A break, and not a visible one:**",
                  "graded rows 59 to 29, independent windows 18 to 17, wins of those windows 8 of 18 to 9 of 17",
                  "(`compute_eligibility`: win rate 67.8% to 55.2%), with 31 resolved rows left out",
                  "The tuner is 3 windows from its floor of 20 (it was 2)",
                  "`strategy_parameter_proposal_history` keeps no definition version",
                  "its market line was already empty before this change",
                  "`last_completed_session_day`",
                  "is `INSUFFICIENT_PANEL`, not `NOT_TOO_STRICT`",
                  "(`config.ACKNOWLEDGED_SHADOW_ROWS`, each at its value)",
                  "The acknowledgement is profile-blind",
                  "it adds two imports, `tbot.compute.timeto` and `tbot.market_calendar`",
                  "**Not locked to paper in code, said plainly.**",
                  "no default or pin was changed",
                  "49 reinstated defects (50 runs with the control), 42 caught",
                  "`ReplayConfig.from_live_config`"):
        assert words in entry, words
    for stale in ("a market line that was taken away", "12 filled windows are still below",
                  "the evening book", "about 18 to about 12"):
        assert stale not in entry, stale


def test_the_break_amendments_named_one_break_when_there_are_three():
    tuner = NIGHT["amend_tuning_loop"]
    for words in ("The tuner's `long_term` sample changes meaning twice",
                  "graded rows 59 to 29 and independent windows 18 to 17 on the ledger of 20 Nov",
                  "`PredictionRow.graded_before_hold_ended` marks a row the old window graded",
                  "Apply still refuses every `long_term` proposal",
                  "The text above stays as the record of 7 Nov 2026"):
        assert words in tuner, words
    same_day = NIGHT["amend_same_day"]
    for words in ("names one break. There are three.", "19 Nov 2026: this entry and PAPER-LOSS-HALTS-OFF",
                  "a graded `long_term` trade needs a filled entry order (LEARN-3)",
                  "graded in a new window (LEARN-5)",
                  "`strategy_parameter_version` holds no row for `long_term`",
                  "06:18:23 ET", "the go-live record says whether it was done",
                  "**Not claimed:** that any reader filters on a break"):
        assert words in same_day, words
    # The old sentence stays as the record.
    old = _sub("- **`long_term` sells every lot the day it is bought (LONG-TERM-SAME-DAY")
    assert "Any later reader of `long_term` outcomes must treat 19 Nov 2026 as a break" in old


PAGE_LEAD = "- **Dashboard honesty, 20-21 Nov 2026 night build (G1 PAGE), display only.**"
NIGHT["page"] = _entry(PAGE_LEAD, section_end="## 8. Honesty")
NIGHT_STANDARD.add("page")
QUOTES["20 Nov 16:39:40 ui changes"] = (
    "i asked about some ui chanegs right did you look into it and found issues and added to build plan",
    "2026-11-20 16:39:40")


@needs("G1")
def test_the_page_entry_named_a_key_or_a_text_the_page_does_not_have():
    entry = NIGHT["page"]
    page = _source("src/tbot/web/static/index.html")
    api = _source("src/tbot/web/api.py")
    for opening in ("^no fresh printed bid to sell against this cycle", "^same-day sale due",
                    "^event flatten due", "^max-hold reached"):
        assert opening in page, opening
    assert "const PAGE_NOT_CURRENT_S=300;" in page
    assert "PAGE REFRESH SLOW" in page and "PAGE NOT CURRENT" in page
    for key in ("strategy_mode", "hidden_removed", "potential_note", "manual_close_attempt_at",
                "long_term_cap", "same_day_only", "quote_stamp", "venue_fee_per_contract"):
        # 5 Dec 2026 (removal, group G1): `strategy_mode` and `hidden_removed` served per strategy and went with the routes of
        # the removed strategies; the entry still names them.
        assert key in api or key in ("strategy_mode", "hidden_removed"), key
        assert f"`{key}`" in entry, key
    for words in ("**A stuck exit that the engine reports only as a cycle finding is not shown on the "
                  "page.**",
                  "`EXIT NOT SENT`, `EXIT NOT FILLING` and `HELD READ:`",
                  "a lot of the shared ladder (`opening_drive`, `macd_rsi`: shadow today) that cannot "
                  "be sold gets no page alert",
                  "`quote_stamp` on `/api/account` (the oldest watch mark only)",
                  "`venue_fee_per_contract`, which is `null` for a fee basis that was not measured",
                  "**No new control, route or POST:**",
                  "GA-B1 (the routine cycle notes that show red) is not built",
                  "29 reinstated defects, 27 caught",
                  "**Not locked to paper in code, said plainly.**"):
        assert words in entry, words
    words16 = QUOTES["20 Nov 16:39:40 ui changes"][0]
    assert f'16:39:40 ET: "{words16}"' in entry


@needs("G1")
def test_the_page_entry_said_a_control_was_added():
    """Section 7: the dashboard is read-only. The page added no control, and the entry says the
    locked list is the one it was."""
    page = _source("src/tbot/web/static/index.html")
    # D12 (25 Nov 2026): the page lost its two other write controls with the model layer (Run Council Now,
    # Apply and Reject): one `method:` key is left (Sell) and two buttons.
    assert page.count("method:") == 1 and page.count("<button") == 2
    from tbot.web import api
    assert api is not None


def test_the_page_entry_said_hunks_h1_and_h2_were_applied_when_they_were_not():
    """H1 and H2 are `app.py` hunks that the integrator applies after G2. The entry says so; when
    they are not on this tree the check is skipped."""
    app = _source("src/tbot/app.py")
    if "the entry filled nothing" not in app or "ENTRY_NOT_FILLED" not in app:
        pytest.skip("hunks H1/H2 of app.py are not applied on this tree")
    assert "macd_rsi_mode" in app


BARS_LEAD = "- **Bar sessions follow the exchange calendar (RULES-8, 20-21 Nov 2026).**"
NIGHT["bars"] = _entry(BARS_LEAD, section_end="## 2. Data honesty")
NIGHT_STANDARD.add("bars")
MONEY_LEAD = "- **Restart seed, a bounded lock for the Sell lane, stale Sell requests"
NIGHT["money"] = _entry(MONEY_LEAD, section_end="## 5. Learning integrity")
NIGHT_STANDARD.add("money")
NIGHT["amend_sell"] = _para("*Amended 21 Nov 2026 (slice 2a built, rule R built and REVERTED, F-L1b built; "
                            "the G2 entry below).*")


def test_the_sell_entry_was_amended_without_keeping_its_old_words():
    """The 20 Nov words stay as the record, and the amendment follows the entry. The pins of the 20
    Nov entry test about the Sell entry's limits therefore hold unchanged."""
    sell = _entry("- **The Sell button sells within seconds", section_end="## 5. Learning integrity")
    for old in ("**Not built.** Slice 2 (`mark_expired`, the cleanup of stale requests, the reconcile-skip "
                "rule R) and the lane thread", "Carried to Friday as plan row F-L1b",
                "sells the new lot, now in about 1 s instead of at the next cycle"):
        assert old in sell, old
    amend = NIGHT["amend_sell"]
    for words in ("**slice 2a is built**",
                  "**Rule R (slice 2b), the reconcile skip, was built and REVERTED on 21 Nov 2026** "
                  "(built `ca71a3e2`, reverted `14990bf7`)",
                  "NOT VERIFIED anywhere in this repository",
                  "`SELL_TO_OPEN` appears nowhere in `src/tbot/broker/`, `engine.py` or `app.py`",
                  "`ll/p21-money-2b-parked` (head `6b30b8e4`)",
                  "needs one `SELL_TO_CLOSE` limit on a flat contract measured at the paper venue first",
                  "**Not built:** rule R and the lane thread",
                  "closed by slice 2a", "Known limit (11) stands",
                  "The text above stays as the record of 20 Nov"):
        assert words in amend, words
    assert amend.index("The text above stays") < amend.index("(1)")
    # No file or test of the group is named inside the Sell entry: the entry test of 20 Nov reads
    # every file and test name in it, and the new work is described in the entry that follows.
    assert not re.search(r"`(?:tests)/test_(?:manual_close_stale|sell_lane_bounded|a_restart_counted)", amend)


def test_the_night_build_added_an_order_site():
    """No order site was added by the night build. Counted on the tree, as the verifiers counted."""
    engine, app = _source("src/tbot/engine.py"), _source("src/tbot/app.py")
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
    assert "LANE_RECONCILE_SKIP_S" not in engine + app
    assert "_note_reconcile_ok" not in engine and "_reconcile_skip_why" not in engine


@needs("G2")
def test_the_money_entry_named_a_constant_or_a_module_the_code_does_not_have():
    from tbot.risk import cost_gate, long_term_take_profit

    app = _source("src/tbot/app.py")
    for line in ("MANUAL_CLOSE_STALE_AFTER_S = 300.0", "MANUAL_CLOSE_REBUY_MARGIN_S = 10.0",
                 "CHAIN_HOT_MAX_DTE_PAPER = 21", "LANE_LOCK_WAIT_S = 0.2"):
        assert re.search(rf"^{re.escape(line)}$", app, re.M), line
    assert long_term_take_profit.TAKE_PROFIT_RANGE == (0.05, 0.30)
    leaf = _source("src/tbot/risk/long_term_take_profit.py")
    assert "tbot.paper_trading" not in "\n".join(
        line for line in leaf.splitlines() if line.lstrip().startswith(("import ", "from ")))
    assert hasattr(cost_gate, "long_term_spread_line")
    bars = _source("src/tbot/data/bars.py")
    assert "session_for" in bars and "def _regular_bounds(" in bars
    for words in ("`tbot.risk.cost_gate.long_term_spread_line`",
                  "`src/tbot/risk/long_term_take_profit.py`, a leaf module that `profile_from_config` also "
                  "calls", "**Observed and not changed:**",
                  "**Rule 2 is the build's own addition to the plan; the review kept it.**",
                  "0 of 197 fills were stamped more than 2 s ahead of the host's clock",
                  "The first verdict was NOT VERIFIED, with one blocking regression",
                  "VERIFIED WITH NOTES: the guards are green",
                  "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`",
                  "**A lesson, said plainly:**", "an `expired` row means nothing was sold",
                  "it is the host, not the build",
                  "Slice 2b: built `ca71a3e2`, reverted `14990bf7`, parked on the local branch "
                  "`ll/p21-money-2b-parked`",
                  "**Not locked to paper in code, said plainly.**",
                  "No order site was added to `engine.py` or `app.py`"):
        assert words in NIGHT["money"], words
    for words in ("Every reader of the property (13 modules:",
                  "A naive bar stamp is still read as host-local time",
                  "a Saturday or a Sunday is never in session, calendar or not (review finding M8)",
                  "**Not locked to paper in code, said plainly.**"):
        assert words in NIGHT["bars"], words


FIVE_LEAD = "- **Five paper-only overrides that stood in force with no dated entry"
NIGHT["five"] = _entry(FIVE_LEAD, section_end="## 5. Learning integrity")
QUOTES.update({
    "13 Oct 13:20:20 graphs": (
        "It has to look into the graphs it has to look into graphs and everything before it makes trade",
        "2026-10-13 13:20:20"),
    "13 Oct 13:20:20 going down": (
        "whenever you think it is going up and if you think that it's going down you have to sell it",
        "2026-10-13 13:20:20"),
    "13 Oct 20:20:35 not able to buy": (
        "If it is not able to buy, then there's an issue with your thing, right?", "2026-10-13 20:20:35"),
    "13 Oct 20:15:14 too much": (
        "That 0.3% is too much, right? That will make you a lot of money. You have to understand where "
        "will that move. Before it moves, you have to buy.", "2026-10-13 20:15:14"),
    "13 Oct 20:15:14 after it moved": ("I don't want it to move after it moved.", "2026-10-13 20:15:14"),
    "13 Oct 20:15:14 right time": (
        "didn't exit in the right time as well when it go profit", "2026-10-13 20:15:14"),
    "18 Oct 23:22:11 macd rsi": (
        "can you do a detailed research on just use macd rsi to buy a sell the options you can make money "
        "out of it", "2026-10-18 23:22:11"),
    "18 Oct 23:22:11 flat": ("detect when flat and ignore.", "2026-10-18 23:22:11"),
    "18 Oct 23:29:41 implement": (
        "dont implement all just implement this macd and rsi end to end to make money",
        "2026-10-18 23:29:41"),
    "18 Oct 23:47:16 stop all": (
        "stop all tasks what you are doing excep tteh macd and rsi search and running now are 6 right "
        "stop them and make the code stable if it is working or not and impkmenet macd and rsi then "
        "merge to main branch make it stable", "2026-10-18 23:47:16"),
    "13 Oct 13:20:37 increase number of trades": (
        "There's no fixed profit. We can increase number of trades, right? Even if we get 23 dollars "
        "profit, and if we do 10 profitable trades, we'll make three hundred trades, right? We had 300 "
        "dollars, right?", "2026-10-13 13:20:37"),
    "13 Oct 20:20:59 file gap": ("Can you remove that 30-minute file gap?", "2026-10-13 20:20:59"),
    "2 Nov 10:52:28 remove news": (
        "Can you remove that news and just work on just the graphs?", "2026-11-02 10:52:28"),
    "2 Nov 10:52:28 ignore news": ("we can ignore news for now", "2026-11-02 10:52:28"),
})


def test_a_quotation_of_the_five_overrides_was_edited_into_a_paraphrase():
    entry = NIGHT["five"]
    for name, (words, stamp) in QUOTES.items():
        if name.split(" ")[0:2] in (["13", "Oct"], ["18", "Oct"], ["2", "Nov"]):
            assert f'"{_flat(words)}"' in entry or _flat(words) in entry, name
            assert stamp.split(" ")[1] + " ET" in entry, f"{name}: {stamp}"


def test_an_override_without_an_entry_was_pinned_to_other_values_than_the_entry_says():
    """The entry names paper defaults, prod pins and rollback dictionaries. Each is read from
    `config.py`, so a change of a pin or a default fails here and the entry must be rewritten."""
    from tbot import config as cfg

    entry = NIGHT["five"]
    d = cfg.DEFAULTS
    assert (d["chart_gate_enabled"], d["chart_gate_mode"]) == (True, "record")
    assert (d["chart_gate_rsi_ceiling"], d["chart_gate_rsi_floor"], d["chart_gate_ema_period"]) == (75.0, 25.0, 20.0)
    assert (d["drive_refire_gap_chart_agrees_min"], d["drive_refire_min_move_change"],
            d["drive_refire_min_move_change_when_chart_agrees"]) == (10.0, 0.003, 0.0015)
    assert cfg.CHART_GATE_PINNED == {
        "chart_gate_enabled": False, "chart_gate_mode": "veto", "drive_refire_gap_chart_agrees_min": 30.0,
        "drive_refire_min_move_change": 0.003, "drive_refire_min_move_change_when_chart_agrees": 0.003,
        "drive_refire_directional": False}
    assert (d["opening_drive_move_threshold"], d["drive_refire_min_gap_min"],
            d["signal_desk_refire_min_gap_min"]) == (0.0015, 1.0, 30.0)
    assert cfg.DRIVE_PROD_FLOORS == {"opening_drive_move_threshold": 0.003, "drive_refire_min_gap_min": 30.0,
                                     "signal_desk_refire_min_gap_min": 30.0}
    assert cfg.DRIVE_TRIGGER_ROLLBACK == {"opening_drive_move_threshold": 0.003, "drive_refire_min_gap_min": 30.0}
    assert (d["exit_first_concession_ticks"], d["exit_retry_max_in_cycle"]) == (3, 1)
    assert cfg.EXIT_FILL_PINNED == {"exit_first_concession_ticks": 0, "exit_retry_max_in_cycle": 0}
    assert cfg.EXIT_FILL_ROLLBACK == cfg.EXIT_FILL_PINNED
    assert (d["macd_rsi_enabled"], d["macd_rsi_mode"], d["macd_rsi_indicator_exit_enabled"]) == (True, "shadow", True)
    assert (d["macd_rsi_rsi_low"], d["macd_rsi_rsi_high"], d["macd_rsi_take_profit_dollars"],
            d["macd_rsi_max_fires_per_day"], d["macd_rsi_min_dte"], d["macd_rsi_rsi_exit"]) == (
                30.0, 70.0, 30.0, 10, 5, 50.0)
    assert cfg.MACD_RSI_PINNED == {"macd_rsi_enabled": False, "macd_rsi_indicator_exit_enabled": False}
    assert cfg.MACD_RSI_ROLLBACK == cfg.MACD_RSI_PINNED
    assert d["news_cluster_enabled"] is True and cfg.PROD_PINNED["news_cluster_enabled"] is True
    assert "news_cluster_enabled" in cfg.ACKNOWLEDGED_SHADOW_ROWS \
        and cfg.ACKNOWLEDGED_SHADOW_ROWS["news_cluster_enabled"][0] is False
    for env in ({"TBOT_PROFILE": "prod"},):
        prod = cfg.load_config(env=env)
        assert prod["chart_gate_enabled"] is False and prod["chart_gate_mode"] == "veto"
        assert (prod["exit_first_concession_ticks"], prod["exit_retry_max_in_cycle"]) == (0, 0)
        assert prod["macd_rsi_enabled"] is False and prod["news_cluster_enabled"] is True
        assert prod["opening_drive_move_threshold"] >= 0.003 and prod["drive_refire_min_gap_min"] >= 30.0
    for words in ("**CHART-GATE (13-14 Oct 2026).**", "**DRIVE-TRIGGER (13 Oct 2026).**",
                  "**EXIT-FILL (13 Oct 2026).**", "**MACD-RSI (18 Oct 2026).**",
                  "**SENSITIVITY-1102-NEWS (2 Nov 2026).**", "**It decides nothing and changes nothing:**",
                  "`CHART_GATE_PINNED`", "`DRIVE_PROD_FLOORS`", "`EXIT_FILL_PINNED`", "`MACD_RSI_PINNED`",
                  "`PROD_PINNED`",
                  "No chart indicator has been shown to have an edge on this bot's trades",
                  "the repository's own study of a near rule found no edge"):
        assert words in entry, words
    for doc in ("docs/chart-gate.md", "docs/drive-trigger.md", "docs/exit-fill.md", "docs/macd-rsi.md"):
        assert f"`{doc}`" in entry and (ROOT / doc).exists(), doc


NIGHT["long_term_rows"] = _sub("*Amended 21 Nov 2026 (the four rollback rows, PAPER-6 and GA-C4):*")


def test_the_long_term_rollback_text_named_the_capital_row_as_a_stop_again():
    """Only `long_term_enabled` false is an off switch of the four rollback rows (R21 reads a capital
    of 0 as no envelope). The amendment says so and the defaults it names are the code's."""
    from tbot import config as cfg
    from tbot.risk import rules as risk_rules

    entry = NIGHT["long_term_rows"]
    assert cfg.LONG_TERM_ROLLBACK == {"long_term_enabled": False, "long_term_capital_dollars": 0,
                                      "long_term_max_cost_per_contract": 10, "long_term_max_fires_per_day": 1}
    d = cfg.DEFAULTS
    assert (d["long_term_enabled"], d["long_term_capital_dollars"], d["long_term_max_cost_per_contract"],
            d["long_term_max_fires_per_day"], d["long_term_stop_fraction"]) == (True, 2000, 1000, 10, 0.20)
    assert hasattr(risk_rules, "r21_long_term_capital_envelope")
    for words in ("**Of the four, only `long_term_enabled` false is an off switch.**",
                  "R21 reads a `long_term_capital_dollars` of 0 as no envelope",
                  "`long_term_mode` not `act` (the tier switch of section 5) also stops new entries",
                  "the stop fraction is 0.20", "The text above stays as the record of 27 Oct"):
        assert words in entry, words
    old = _sub("*Long-term strategy, 2026-10-27 (LONG-TERM)")
    assert "Rollback needs no deploy and is four rows to **set**" in old


def test_a_night_entry_was_filed_under_the_wrong_section():
    """Section 1: the bars entry. Section 2: after the Loop timing entry, the small fixes and the log
    pointer. Section 4: the money entry after the Sell entry, then the five overrides. Section 5: the
    review after SHADOW-DAILY-TUNING, then the learner fixes. Section 6: the mirror. Section 7: the page,
    after the Sell pointer. Section 8: polite polling after the terms bullet."""
    at = CLAUDE.index
    assert at("## 1. Time and dates") < at(BARS_LEAD) < at("## 2. Data honesty")
    assert at("- **Loop timing, 20 Nov 2026") < at(SMALL_LEAD) < at("- **Log lines that a reader parses") \
        < at("## 3. The model boundary")
    assert at("*Amended 21 Nov 2026 (gap audit rank 7") < at("- **MACD/RSI watcher, 20 Nov 2026") \
        < at("*Amended 21 Nov 2026 (row 30b") < at("- **Loop timing, 20 Nov 2026")
    assert at("- **The Sell button sells within seconds") < at("*Amended 21 Nov 2026 (slice 2a built") \
        < at(MONEY_LEAD) < at(FIVE_LEAD) < at("- **Account state is recomputed") < at("## 5. Learning integrity")
    assert at("- **Daily shadow tuning with no sample floor (SHADOW-DAILY-TUNING") \
        < at("*Amended 21 Nov 2026 (RULES-7") < at(REVIEW_LEAD) < at(LEARN_LEAD) < at("## 6. Failure and resilience")
    assert at("- **A cycle never raises.**") < at(MIRROR_LEAD) < at("## 7. Interface")
    assert at("- **Apply, Reject and Sell, documented at last") < at(PAGE_LEAD) < at("## 8. Honesty")
    assert at("- **Terms of service are respected.**") < at(POLITE_LEAD) < at("## Working practice")


# ---------------------------------------------------------------------------------------------
# Rollback lines (finding T14 of the review). A rollback line that names commits is a promise that
# `git revert --no-commit <them>` applies. Each sequence an entry states is APPLIED here, in a
# throwaway shared clone of this repository checked out at HEAD, so a wrong order or an
# incomplete set fails the build. (The first version only checked that the commits exist; it
# passed while five rollback lines did not apply.)
# ---------------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Revert:
    """One stated revert sequence."""
    commits: tuple[str, ...]
    after: str = ""                     # a `git rev-list --no-merges` range whose commits follow ``commits``
    settle: tuple[str, ...] = ()        # paths whose conflict the entry says to settle with `git rm -f`
    same_as: tuple[tuple[str, str], ...] = ()   # (ref, path): the path equals the ref's text afterwards
    restore: tuple[tuple[str, str], ...] = ()   # (ref, path): `git checkout ref -- path` BEFORE the revert
    base: str = ""                      # the commit the sequence is applied to; empty is HEAD

    def stated(self) -> str:
        """How the entry states it: the hashes in order, or the command that lists the rest."""
        return " ".join(self.commits) or f"--no-merges {self.after}"


# The G3 commits on the join, newest first, from the hunks commit (H4, H5) down: the whole group.
G3_GROUP = ("a7700b58", "7c36e346", "0e7b8f9d", "b8e29041", "011d1e17", "06cebd9a", "1138b4d4", "0c45406f", "77dc1a10", "579393d9", "71ab03d8", "e24f9be8", "6ef853f5", "fddcee04", "0b746ad0", "d77765cf", "857f61c8", "eef2fe8f", "a2f3646e", "292d433e", "9a608a41", "995602e5", "8b2c7f0a", "5e08e820", "ee00d574", "e82547e3", "9342086e", "ae096171", "2abaeef7")

ROLLBACKS: dict[str, list[Revert]] = {
    "mirror": [Revert(("bebc357b", "47831d7f", "b4562e30", "9393cd5f", "b9d3dd6e", "ed98e5e5"))],
    "polite": [Revert(("92de1f61", "b5c0eacc", "0072e0a4")), Revert(("fe583d9f",))],
    "chain_rank7": [Revert(("a2a2e5ba", "c5d398b8"))],
    "watcher_30b": [Revert(("b262858e",))],
    "bars": [Revert(("dc90db32", "929a1c94"), settle=("tests/test_bar_regular_session_follows_the_exchange_calendar.py",),
                    same_as=(("99493c58", "src/tbot/data/bars.py"),))],
    "money": [Revert(("88222504",)), Revert(("4052e5da", "22aee480")),
              Revert(("d960fc80", "befb56fd", "6b30b8e4")),
              Revert(("dc90db32", "f372e92e", "523a6d9b", "c11be47c", "9e3d1815")),
              Revert(("dc90db32", "f372e92e", "523a6d9b", "c11be47c", "9e3d1815", "da618d6a")),
              Revert(("14990bf7", "b591423a", "ca71a3e2")),
              Revert(("d960fc80", "4052e5da", "dc90db32", "f372e92e", "523a6d9b", "befb56fd", "14990bf7",
                      "6b30b8e4", "b591423a", "ca71a3e2", "c11be47c", "22aee480", "9e3d1815", "da618d6a",
                      "88222504", "929a1c94"))],
    "review": [Revert(G3_GROUP, restore=(("166e49a2^", "tests/test_nothing_reads_the_position_price_snapshot.py"),)),
               Revert(("a7700b58", "7c36e346", "0e7b8f9d", "b8e29041", "011d1e17", "06cebd9a",
                       "1138b4d4", "0c45406f", "77dc1a10", "579393d9", "71ab03d8", "e24f9be8", "6ef853f5",
                       "fddcee04", "0b746ad0", "d77765cf", "857f61c8", "eef2fe8f", "a2f3646e", "292d433e",
                       "9a608a41", "995602e5", "8b2c7f0a", "5e08e820"),
                      restore=(("166e49a2^", "tests/test_nothing_reads_the_position_price_snapshot.py"),)),
               Revert(("06cebd9a",)), Revert(("9342086e",)), Revert(("a7700b58",))],
    "learn": [Revert(("9532b3ca",)), Revert(("994823c5",)), Revert(("02036c7f",)),
              Revert(("ae088d85", "347771b2")), Revert(("0a1e6cf1", "b2973bb1", "982d21fd", "b3090634", "191b91db")),
              Revert(("4e48307a", "cb803e8e", "f64b7062", "dcf3e26b")),
              Revert(("02036c7f", "23ba1311")), Revert(("02036c7f", "f1258204")),
              Revert(("02036c7f", "e8635244")), Revert(("02036c7f", "e8635244", "8d8ea6a8")),
              Revert(("02036c7f", "722af3f0", "79a12a87")),
              Revert(("0a1e6cf1", "ae088d85", "02036c7f", "4e48307a", "cb803e8e", "b2973bb1", "722af3f0",
                      "982d21fd", "f64b7062", "b3090634", "e8635244", "994823c5", "dcf3e26b", "79a12a87",
                      "8d8ea6a8", "191b91db", "9532b3ca", "f1258204", "347771b2", "23ba1311"))],
    "page": [Revert(("6c47e222",)), Revert(("6c47e222",), after="59c1e93d^1..59c1e93d^2")],
    "small": [Revert(("db886661",)), Revert(("370439f2",)), Revert(("280416c8",)), Revert(("d629ad93",)),
              Revert(("a6110cea",)), Revert(("6c08a1b4",)),
              Revert(("5de349d3", "4671a114", "5a51028a"))],
}
# The wave-1 head that went live on 21 Nov 2026 (15:36:46 ET). The orders above were written for it. Wave 2 edits files
# that wave-1 commits created, so on a later head some of them conflict (J1 and L8 of the wave-2 join): they are
# applied on this commit, and CLAUDE.md says to take wave 2 out first (its paragraph "Rollback orders of the night
# build"). `test_wave_two_taken_out_did_not_leave_the_wave_one_tree` proves that taking wave 2 out leaves the files
# these orders touch as they are here.
NIGHT_21_BASE = "c621dc5e"
ROLLBACKS = {name: [dataclasses.replace(rev, base=NIGHT_21_BASE) for rev in revs] for name, revs in ROLLBACKS.items()}

# Sequences the old text stated, which do NOT apply. The harness must see each fail.
WRONG_ORDERS: tuple[Revert, ...] = (
    Revert(("929a1c94", "dc90db32")),                                   # bar sessions, oldest first (T1)
    Revert(("166e49a2", "a7700b58")),       # G3 run led by the allowance's revert: 4d15762f edits its line (21 Nov)
    Revert(("ed98e5e5", "b9d3dd6e", "9393cd5f", "b4562e30", "47831d7f", "bebc357b")),   # mirror, oldest first
    Revert(("c5d398b8", "a2a2e5ba")),                                   # rank 7, oldest first
    Revert(("5a51028a",)),                                              # DATA-9 without its two later commits
    Revert(("351c4300", "646e23e6")),                                   # G1 P1 pair (T5)
    Revert(("2b81093f", "a0a4fbdc")),                                   # G1 mirror cell pair (T5)
    Revert(("3e1ce31e",)),                                              # G1 RD20-1 label alone (T5)
    Revert(("23ba1311",)),                                              # LEARN-9 alone, the wording commit sits on it (T4)
    Revert(("347771b2", "ae088d85")),                                   # LEARN-7 oldest first (T4)
    Revert(("8d8ea6a8",)),                                              # LEARN-1 alone (T4)
    Revert(("e8635244",)),                                              # LEARN-4 alone (T4)
    Revert(("5e08e820",)),                                              # RD20-1 alone (T3)
    Revert(("6ef853f5",)),                                              # the real-data fix "first" (T3)
    Revert(("2abaeef7",)),                                              # RULES-7 alone (T3)
    Revert(("da618d6a",)),                                              # F-L1b alone (T2)
    Revert(("b591423a",)),                                              # L-C6 alone, rule R sits on it (T2)
    Revert(("f372e92e", "c11be47c", "9e3d1815")),                       # slice 2a, the first text (T2)
)

# ---------------------------------------------------------------------------------------------
# Wave 2 of the night build (21 Nov 2026): W2-SCHEMA, W2-RECORDS, W2-LEARN, W2-PAGE, W2-MONEY, joined at
# `18cc8241`. One entry per group, in the section of its subject, each with the standard words of the night and the
# words of 21 Nov. Their revert orders are applied on `W2_LIVE_HEAD` (below), the wave-2 head that went live.
# ---------------------------------------------------------------------------------------------
W2_JOIN_HEAD = "18cc8241"
# The wave-2 head that went live on 22 Nov 2026 (02:25 ET): `base_tsla` `04a39e66` (the CLAUDE.md step `2901ccf4` and a
# docs commit on the join head). The wave-2 orders below were written and tested for it. Wave 3 edits files that
# wave-2 commits created (W3-PAGE: `web/api.py` and `index.html`), so on a later head some of them conflict (the
# wave-3 join, 22 Nov 2026: `d27f8023 838cd23a`, the W2-PAGE group and the whole wave). They are applied on this
# commit, as the wave-1 orders are applied on `c621dc5e`; with wave 3 joined, wave 3 comes out first.
W2_LIVE_HEAD = "04a39e66"
W2_LEADS = {
    "w2_schema": ("- **Schema v23: the recorded book says its part of the day and its scope", "## 3. The model boundary"),
    "w2_money": ("- **Paper sells AT the exact target and stop (LONG-TERM-EDGE and LADDER-EDGE)", "## 5. Learning integrity"),
    "w2_records": ("- **Shadow records of wave 2: a MACD/RSI signal counted once", "## 6. Failure and resilience"),
    "w2_learn": ("- **Every reader of `long_term_prediction` is listed and a new one fails the build",
                 "## 6. Failure and resilience"),
    "w2_page": ("- **Dashboard honesty, wave 2 (W2-PAGE, 21 Nov 2026), display only.**", "## 8. Honesty"),
}
for _name, (_lead, _end) in W2_LEADS.items():
    NIGHT[_name] = _entry(_lead, section_end=_end)
    NIGHT_STANDARD.add(_name)
NIGHT["w2_note"] = _para("**Rollback orders of the night build (21 Nov 2026).**")
QUOTES.update({
    "21 Nov 13:01:52 in parallel": ("work in parallel and try completing all items", "2026-11-21 13:01:52"),
    "21 Nov 17:48:54 push": ("once all are done let me know push everything is remote repo and let me know",
                             "2026-11-21 17:48:54"),
    "21 Nov 17:49:05 dont start": ("dont start with other items", "2026-11-21 17:49:05"),
    "21 Nov 23:33:15 continue": ("continue and start on items now", "2026-11-21 23:33:15"),
    "21 Nov 19:00:26 lines 1 and 12": (
        "Okay, I approve 1. For the second question, I didn't understand it. and 12. Okay, you can do it.",
        "2026-11-21 19:00:26"),
    "21 Nov 18:28:57 everything is good": ("Apart from it, whatever you have told, everything is good.",
                                           "2026-11-21 18:28:57"),
})
W2_STANDARD = ("21 Nov 13:01:52 in parallel", "21 Nov 17:48:54 push", "21 Nov 17:49:05 dont start",
               "21 Nov 23:33:15 continue")

ROLLBACKS.update({
    "w2_note": [Revert((), after="c621dc5e..18cc8241 ^2505a1bd")],
    "w2_schema": [Revert(("b0165a08",)), Revert(("ff971159", "7ee650f1", "3dffb292", "687b9b77")),
                  Revert(("a1d10aa9", "b0165a08", "ff971159", "e9c4af09", "7ee650f1", "6f7b8535", "0412b513",
                          "3b3a97bc", "2ad586e8", "3fb1a115", "3dffb292", "e153f0ae", "409a9774", "cfc619ca",
                          "229ce952", "4e256f00", "732eaebe", "687b9b77", "b83f2dc4"))],
    "w2_records": [Revert(("8080dbd9",)),
                   Revert(("b8d30269", "8080dbd9", "c7c2ca68", "51e52417", "70f63bee", "197c958c", "61d60f0b",
                           "78fcafb5", "78762600", "4f884e71", "39c849ed", "67eaf58e", "cdd93c19", "42d9bd2b",
                           "8aab50cf", "468f230d", "31f2bb0d", "b28c67b6", "3c978d93", "bf57465e", "90981c42",
                           "00a73e72", "10dc3a17", "87e3a59d", "26eaa4aa"))],
    "w2_learn": [Revert(("900f13f7",)), Revert(("2fac18e6",)), Revert(("7134d1f9",)),
                 Revert(("e891f117", "85519ceb", "128ad004", "5f1bafd7", "f013fa99")),
                 Revert(("e891f117", "85519ceb", "128ad004", "5126d5ad", "87424e19", "f6881109", "5f1bafd7",
                         "f013fa99", "2fac18e6", "900f13f7", "d587001d", "a3c07b03", "bafbc50f", "b67eef86",
                         "edb9bb5e", "7134d1f9", "d36af843"))],
    "w2_page": [Revert(("e8f2e99b", "db0f5fde")), Revert(("d27f8023", "838cd23a")), Revert(("a99d0a6c",)),
                Revert(("cdddad86",)), Revert(("556b6113", "02b281bc", "730fd00c")), Revert(("6dd60641",)),
                Revert(("c8cabd29", "6dd60641", "3c400ccc", "e8f2e99b", "f9a34668", "556b6113", "c9fc7fdf",
                        "d27f8023", "f6cc4a6a", "02b281bc", "d6d7a49a", "730fd00c", "cdddad86", "6f2b544a",
                        "3ec1a46a", "b2efa708", "ee9dc2bd", "a99d0a6c", "838cd23a", "445c6072", "6ca06e67",
                        "74a2577b", "aecebf32", "ac70dc83", "abc76025", "55d69920", "db0f5fde"))],
    "w2_money": [Revert(("f3eac7e4",)), Revert(("0b16cb52", "c73bd3b0")), Revert(("78b039fd",)),
                 Revert(("b20865ad", "01829dd7", "87b6d859")), Revert(("7aedca7b",)),
                 Revert(("f0079f2a", "aaaf6f63", "edc1eee5", "f97bebed")),
                 Revert(("4f3ef613", "aa4868c5", "015ae7d8", "edc1eee5", "a527f5de", "0decbae9")),
                 Revert(("18cc8241", "479a4881", "f0079f2a", "9e81c647", "b20865ad", "4f3ef613", "aa4868c5",
                         "996a7ac8", "2d72eea7", "edc1eee5", "67c1a5e2", "015ae7d8", "a527f5de", "0decbae9",
                         "782ff8a8", "d48947cf", "aaaf6f63", "f97bebed", "273a1ba3", "01829dd7", "87b6d859",
                         "78b039fd", "10cbe5ce", "0b16cb52", "c73bd3b0", "5767e2e8", "f5549f1e", "090b1360",
                         "9060ab3c", "9d8f8240", "7aedca7b", "f3eac7e4"))],
})
ROLLBACKS = {name: ([dataclasses.replace(rev, base=W2_LIVE_HEAD) for rev in revs] if name.startswith("w2_") else revs)
             for name, revs in ROLLBACKS.items()}

WRONG_ORDERS = (
    *(dataclasses.replace(rev, base=NIGHT_21_BASE) for rev in WRONG_ORDERS),
    # Wave 2, on the wave-2 head: two orders that look complete and are not.
    Revert(("7ee650f1", "3dffb292", "687b9b77"), base=W2_LIVE_HEAD),    # D7 without its follow-up ff971159 (W2-SCHEMA)
    Revert(("e891f117", "5f1bafd7", "f013fa99"), base=W2_LIVE_HEAD),    # the council's day count without the reader guard's edits
)


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _in(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300,
                          env=_clean_env())


@pytest.fixture(scope="module")
def throwaway_clone(tmp_path_factory):
    """A shared clone of this repository at HEAD. Skips, with the reason, when there is no repository."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git): the revert sequences cannot be applied")
    try:
        head = _in(ROOT, "rev-parse", "HEAD")
        if head.returncode != 0:
            pytest.skip("git cannot read HEAD here")
        where = tmp_path_factory.mktemp("rollback") / "clone"
        made = subprocess.run(["git", "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(where)],
                              capture_output=True, text=True, timeout=300, env=_clean_env())
        if made.returncode != 0:
            pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
        got = _in(where, "checkout", "--detach", "-q", head.stdout.strip())
        if got.returncode != 0:
            pytest.skip(f"could not check out HEAD in the clone: {got.stderr.strip()[:120]}")
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"git is not usable here: {exc}")
    return where, head.stdout.strip()


def _try_revert(clone: pathlib.Path, head: str, rev: Revert) -> tuple[bool, str]:
    """Apply the sequence on a clean HEAD. True when it applies as the entry says, else the reason."""
    _in(clone, "revert", "--quit")
    if _in(clone, "reset", "--hard", "-q", rev.base or head).returncode != 0:
        return False, f"cannot check out {rev.base or head} here"
    _in(clone, "clean", "-fdq")
    for ref, path in rev.restore:
        if _in(clone, "checkout", ref, "--", path).returncode != 0:
            return False, f"`git checkout {ref} -- {path}` failed"
    commits = list(rev.commits)
    if rev.after:
        listed = _in(clone, "rev-list", "--no-merges", *rev.after.split())
        if listed.returncode != 0 or not listed.stdout.split():
            return False, f"git rev-list --no-merges {rev.after} gave nothing"
        commits += listed.stdout.split()
    missing = [c for c in commits if _in(clone, "cat-file", "-e", f"{c}^{{commit}}").returncode != 0]
    if missing:
        return False, f"not commits here: {missing[:3]}"
    done = _in(clone, "revert", "--no-commit", *commits)
    if done.returncode != 0:
        unmerged = set(_in(clone, "diff", "--name-only", "--diff-filter=U").stdout.split())
        if unmerged != set(rev.settle):
            return False, f"conflict in {sorted(unmerged)}; the entry settles {sorted(rev.settle)}"
        _in(clone, "rm", "-f", "-q", *rev.settle)
        if _in(clone, "diff", "--name-only", "--diff-filter=U").stdout.strip():
            return False, "still unmerged after the settle step"
    for ref, path in rev.same_as:
        if _in(clone, "diff", "--quiet", ref, "--", path).returncode != 0:
            return False, f"{path} is not the text of {ref} afterwards"
    return True, "applies"


def _reset(clone: pathlib.Path, head: str) -> None:
    _in(clone, "revert", "--quit")
    _in(clone, "reset", "--hard", "-q", head)
    _in(clone, "clean", "-fdq")


def _sequences():
    return [(name, rev) for name, revs in ROLLBACKS.items() for rev in revs]


@pytest.mark.parametrize("name,rev", _sequences(), ids=lambda v: v if isinstance(v, str) else v.stated()[:24])
def test_a_stated_revert_order_did_not_apply(name, rev, throwaway_clone):
    """Each sequence the entry states is applied to a clean copy of HEAD, and the entry names it in the
    order tested (a multi-commit sequence as one run of hashes, newest first)."""
    clone, head = throwaway_clone
    entry = NIGHT[name]
    if rev.after:
        assert f"`git rev-list --no-merges {rev.after}`" in entry, (name, rev.after)
        assert rev.stated() in entry, (name, rev.stated())
    else:
        assert rev.stated() in entry, f"{name}: the entry no longer states `{rev.stated()}`"
    for ref, path in rev.restore:
        assert f"`git checkout {ref} -- {path}`" in entry, f"{name}: the entry does not state the restore of {path}"
    ok, why = _try_revert(clone, head, rev)
    assert ok, f"{name}: `git revert --no-commit {rev.stated()}` {why}"


def test_the_rollback_harness_cannot_see_a_wrong_order(throwaway_clone):
    """The harness must FAIL a sequence that does not apply. These are orders the first text stated (the
    bar sessions' is finding T1 of the review): each conflicts, and the harness says so."""
    clone, head = throwaway_clone
    for rev in WRONG_ORDERS:
        ok, why = _try_revert(clone, head, rev)
        assert not ok, f"the harness passed a wrong order: {rev.stated()}"
        assert "conflict" in why, why


def test_the_bar_rollback_line_hid_the_conflict_it_settles():
    """T1: the line said two commits, in the wrong order, and no conflict. It names the order, the one
    file removed by hand and the text the module has afterwards."""
    entry = NIGHT["bars"]
    for words in ("`git revert --no-commit dc90db32 929a1c94` (newest first)",
                  "`git rm -f tests/test_bar_regular_session_follows_the_exchange_calendar.py` for the one "
                  "modify/delete conflict", "`523a6d9b`, a test commit of the money group, also edits that test file",
                  "`src/tbot/data/bars.py` is then the text from before RULES-8",
                  "Either commit alone, or the two in the other order, conflicts",
                  "found one equivalent mutant", "its note 4 says"):
        assert words in entry, words
    assert "revert `929a1c94` and `dc90db32`" not in entry


def test_the_money_rollback_line_said_one_commit_per_item():
    """T2: the first line said every item reverts alone, newest first, not tried. Four of six did not."""
    entry = NIGHT["money"]
    for words in ("The commits of this group are not independent: each sequence below was applied to a clean "
                  "copy of the join head (the entry test does it again)",
                  "Slice 2a reverts only as a run, newest first:",
                  "F-L1b goes only with slice 2a:", "L-C6 `b591423a` conflicts alone",
                  "(the first and the last cancel, so rule R stays out and only the L-C6 line goes)",
                  "The whole group reverts clean, newest first, 16 commits:",
                  "it does NOT remove the stale-request expiry of slice 2a",
                  "R3, the single source of the take-profit value rests on value tests",
                  "note 3, the RULES-2 file has no untagged BUY", "note 4, the weekend test named for the "
                  "Eastern day cannot fail"):
        assert words in entry, words
    assert "(not tried in a scratch clone)" not in entry and "one commit per item, newest first" not in entry


def test_the_review_rollback_line_said_each_item_reverts_alone():
    """T3: 18 of the 20 commits the first line named conflict alone. The line says so, gives the run, and
    states the allowance of the join's `166e49a2` and the full-suite facts the integrator gave."""
    entry = NIGHT["review"]
    for words in ("**The rest does not revert one commit at a time.**",
                  "18 of the 20 commits this entry first named conflict alone, `5e08e820` (RD20-1) and "
                  "`6ef853f5` included",
                  "only `9342086e` (UI-N10), `06cebd9a` and the hunks commit `a7700b58` are clean alone",
                  "Then revert newest first and stop at the item you want out:",
                  "With the restore first, the whole run is clean on the join head",
                  "a `git revert` of `166e49a2` conflicts in that file",
                  "To take RD20-1 out, revert the run down to and including `5e08e820`",
                  "`6ef853f5` is not reverted \"first\": it conflicts alone",
                  "**The allowance of `166e49a2`, and the full suite.**",
                  "allows ONE offline research reader, named, and pins it to its isolation guard",
                  "`test_every_allowed_research_reader_is_cut_off_from_the_desk`",
                  "20,496 passed and 2 failed",
                  "`test_no_sql_select_against_the_table_exists_outside_its_own_module` (fixed by `166e49a2`)",
                  "`test_the_default_breaker_clock_counts_the_time_the_machine_slept` (environmental: the host's "
                  "clock offset after the reboot; it fails at the base too, see the money entry)"):
        assert words in entry, words
    assert "`6ef853f5` touches three items and is reverted first" not in entry
    guard = _source("tests/test_nothing_reads_the_position_price_snapshot.py")
    assert "RESEARCH_READERS" in guard and "def test_every_allowed_research_reader_is_cut_off_from_the_desk" in guard
    assert "def test_no_sql_select_against_the_table_exists_outside_its_own_module" in guard
    assert "def test_the_default_breaker_clock_counts_the_time_the_machine_slept" in _source(
        "tests/test_the_breaker_survives_sleep_and_dns.py")


def test_the_learn_rollback_line_said_one_commit_per_item():
    """T4: eight of eleven items did not revert as listed; the wording commit goes first for five."""
    entry = NIGHT["learn"]
    for words in ("The items are not independent (each sequence below was applied to a clean copy of the join "
                  "head, and the entry test does it again)",
                  "The wording commit `02036c7f` also edits LEARN-9, PAPER-6, LEARN-1, LEARN-4 and DATA-1, so it "
                  "goes FIRST for any of them",
                  "LEARN-1 `02036c7f e8635244 8d8ea6a8` (LEARN-4 sits on LEARN-1)",
                  "All 20 commits revert clean newest first:",
                  "49 reinstated defects (50 runs with the control), 42 caught, 7 survive. Six are gaps",
                  "and one is an equivalent mutant (today taken as the UTC date in `last_completed_session_day`)",
                  "the gap register's figure, GA-B2: 11 settings warnings repeating 305 times a day each, 53% of "
                  "the WARNING lines; not re-measured here"):
        assert words in entry, words
    for stale in ("reverted with `git revert --no-commit`. LEARN-9 `23ba1311`", "50 reinstated defects, 42 caught",
                  "(about 305 a day each, 53% of all WARNING lines;"):
        assert stale not in entry, stale


def test_the_page_rollback_line_said_revert_the_items_commits():
    """T5: every item edits the one `index.html`; none of the named commits reverts alone."""
    entry = NIGHT["page"]
    for words in ("One item's commits do not revert alone: the page is one `index.html` that every item edits",
                  "the P1 pair `351c4300 646e23e6`, the mirror cell `2b81093f a0a4fbdc` and the RD20-1 label "
                  "`3e1ce31e` all conflict",
                  "Revert as a run, newest first, and stop at the item you want out:",
                  "`6c47e222` (hunks H1 and H2, which revert with the group and are clean alone)",
                  "listed by `git rev-list --no-merges 59c1e93d^1..59c1e93d^2` in that order",
                  "H1 and H2 are `app.py` hunks and need one"):
        assert words in entry, words
    assert "Revert the item's commits and restart" not in entry


def test_a_quotation_said_to_be_missing_from_the_transcript_was_in_it():
    """T6: two messages he sent while a turn ran are not `user` records. The entry quotes both, the reader
    finds them, and the entry no longer says the transcript does not hold them."""
    entry = NIGHT["five"]
    for name in ("13 Oct 13:20:37 increase number of trades", "13 Oct 20:20:59 file gap"):
        words, stamp = QUOTES[name]
        assert f'"{words}"' in entry, name
        assert stamp.split(" ")[1] + " ET" in entry, stamp
    for stale in ("no message with those words is in this transcript",
                  "no message with that request was found in this transcript",
                  "Where the code cites words that this transcript does not hold, the paragraph says so"):
        assert stale not in entry, stale
    for words in ("Every quotation was found in the transcript, in messages he typed or sent while a turn ran.",
                  "in a message he sent while a turn ran (13 Oct 2026, 13:20:37 ET)",
                  "It is read as a wish for more entries; he did not say how",
                  "The word \"file\" is read as \"fire\" (speech to text; the code's note says the misheard word "
                  "was \"gap\", which the transcript does not show)",
                  "It is read as the order to take the 30-minute re-fire gap out"):
        assert words in entry, words


def test_the_transcript_reader_missed_a_message_sent_while_a_turn_ran():
    """The reader reads the three shapes of a message of his. Built records, not the file."""
    queued_list = {"type": "attachment", "timestamp": "2026-10-13T17:20:37.107Z",
                   "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": "a b"}]}}
    queued_text = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "c d"}}
    enqueue = {"type": "queue-operation", "operation": "enqueue", "content": "e f"}
    removed = {"type": "queue-operation", "operation": "remove", "content": "e f"}
    other = {"type": "attachment", "attachment": {"type": "hook_success", "prompt": "no"}}
    typed = {"type": "user", "message": {"content": "g h"}}
    assert [_message_text(r) for r in (queued_list, queued_text, enqueue, removed, other, typed)] == [
        "a b", "c d", "e f", None, None, "g h"]


def test_the_macd_rsi_quotation_was_a_request_for_research_quoted_as_the_instruction():
    """T7: the 23:22:11 message asks for research; the build order is the 23:29:41 message."""
    entry = NIGHT["five"]
    for words in ("23:22:11 ET, a request for research:", "later in the same message, \"detect when flat and ignore.\"",
                  "23:29:41 ET, the order to build:"):
        assert words in entry, words
    assert 'ET: "just use macd rsi to buy a sell the options' not in entry


def test_the_macd_rsi_paper_values_were_called_the_defaults_when_paper_runs_six_rows():
    """T8: paper does not trade the 30 and 70 of the defaults; six rows set on 18 Nov at 14:19 ET differ. Since the
    CLAUDE.md step of the wave-2 join the entry says 44.3 for `macd_rsi_rsi_low`, with his words of 21 Nov 19:00:26 ET
    and the go-live command (the comment below is fix B's, kept as it was so that fix B still reverts cleanly)."""
    from tbot import config as cfg

    rows = {k: v for k, (v, reason) in cfg.ACKNOWLEDGED_SHADOW_ROWS.items()
            if k.startswith("macd_rsi_") and "14:19" in reason}
    # Join fix B of the wave-2 join (21 Nov 2026): `macd_rsi_rsi_low` moved from 45 to 44.3 on the operator's words of
    # 19:00:26 ET (his line 12), so its reason now names the 21 Nov decision and the 18 Nov 14:19 ET row it replaces. The
    # other five rows are the 18 Nov 14:19 ET rows as before. The ENTRY text below still says 45 until the CLAUDE.md step
    # of the wave-2 join rewrites it; edit the words below in that step, with the new value.
    assert rows == {"macd_rsi_rsi_low": 44.3, "macd_rsi_rsi_high": 55.0, "macd_rsi_adx_flat": 5.0,
                    "macd_rsi_cooloff_min": 0.0, "macd_rsi_last_signal_min": 385.0, "macd_rsi_max_fires_per_day": 15}
    entry = NIGHT["five"]
    words12, stamp12 = QUOTES["21 Nov 19:00:26 lines 1 and 12"]
    for words in ("The values above are the built-in defaults. Paper runs six lenient rows over them "
                  "(`ACKNOWLEDGED_SHADOW_ROWS`), set by hand on 18 Nov 2026 at 14:19 ET, one of them moved on 21 Nov "
                  "2026:",
                  "`macd_rsi_rsi_low` 44.3, `macd_rsi_rsi_high` 55, `macd_rsi_adx_flat` 5, `macd_rsi_cooloff_min` 0, "
                  "`macd_rsi_last_signal_min` 385 and `macd_rsi_max_fires_per_day` 15",
                  "`macd_rsi_rsi_low` was 45 from 18 Nov 14:19 ET",
                  f"His words of 21 Nov 2026, {stamp12.split(' ')[1]} ET, to line 12", f'"{words12}"',
                  "`python -m tbot.storage.config_sync --set macd_rsi_rsi_low 44.3` (dry run first)",
                  "until it is set, the boot names the row at 45 as not acknowledged (INFO)"):
        assert words in entry, words
    assert "`macd_rsi_rsi_low` 45," not in entry
    assert "the paper values above are the built-in defaults" not in entry


def test_the_chart_gate_text_said_ten_minutes_bind_and_named_one_of_two_rollback_rows():
    """T9: the re-entry wait is the smaller of the two gaps, one minute on paper; the rollback is two rows."""
    from tbot import config as cfg

    assert cfg.CHART_GATE_ROLLBACK == {"chart_gate_enabled": False, "drive_refire_directional": False}
    assert cfg.DEFAULTS["drive_refire_directional"] is True
    assert (cfg.DEFAULTS["drive_refire_min_gap_min"], cfg.DEFAULTS["drive_refire_gap_chart_agrees_min"]) == (1.0, 10.0)
    assert "NEVER longer than the base" in _source("src/tbot/shadow_learning/compute/opening_drive.py")
    entry = NIGHT["five"]
    for words in ("waits `drive_refire_min_gap_min`, or `drive_refire_gap_chart_agrees_min` (10 minutes) when that "
                  "is shorter, if the gate is on and has just passed",
                  "so the wait is one minute and the 10-minute number does not bind; on prod it is 30 and the gate "
                  "is off",
                  "the two rows of `CHART_GATE_ROLLBACK`, `chart_gate_enabled` false and "
                  "`drive_refire_directional` false"):
        assert words in entry, words
    assert "(10 minutes) when the gate is on and has just passed, 30 otherwise" not in entry


def test_the_small_fixes_entry_said_the_risk_diff_was_one_file_at_the_join():
    """T10: true of G5's commit, false on the join head, where G2 adds two files under `risk/`."""
    entry = NIGHT["small"]
    assert "in G5's commit `db886661` the only file of `src/tbot/risk/` is `r17_report.py`; the join also holds " \
           "G2's additive `cost_gate.py` and `long_term_take_profit.py`, section 4" in entry
    assert "the diff of `src/tbot/risk/` is that one file" not in entry
    shown = _in(ROOT, "show", "--stat", "--format=", "db886661")
    if shown.returncode != 0:
        pytest.skip("git cannot show db886661 here")
    assert [ln.split("|")[0].strip() for ln in shown.stdout.splitlines() if "src/tbot/risk/" in ln] == [
        "src/tbot/risk/r17_report.py"]


def test_the_sell_amendment_said_a_request_expires_at_once_when_the_contract_is_not_held():
    """T11: rule 1 acts only on a request older than `MANUAL_CLOSE_STALE_AFTER_S` (300 s)."""
    amend = NIGHT["amend_sell"]
    assert "A pending request for a contract the book does not hold, once the request is 300 s old or older, or " \
           "for a lot opened more than 10 s after the request was written, is expired at the next pickup" in amend
    assert "has not held for 300 s" not in amend   # R1 (re-check): it read as "not held during those 300 s"
    assert "A pending request for a contract the book does not hold, or for a lot" not in amend
    app = _source("src/tbot/app.py")
    assert re.search(r"^MANUAL_CLOSE_STALE_AFTER_S = 300\.0$", app, re.M)
    assert "if age < MANUAL_CLOSE_STALE_AFTER_S" in app


def test_the_tuning_amendment_said_both_lists_when_it_meant_the_pins_and_the_allow_list():
    """T12: `deny_list()` removes the two keys; they are on the pin dictionaries and the allow-list, not on
    the deny list. The old overlap rule (allow and deny never meet) therefore still holds."""
    from tbot.research import eod_review as er

    keys = {"opening_drive_move_threshold"}
    assert keys <= er.shadow_allow_list() and not keys & er.deny_list()
    # W3-REVIEW (21 Nov 2026): the review never switches a strategy off, so `macd_rsi_enabled` moved to the deny list.
    assert "macd_rsi_enabled" in er.deny_list() and "macd_rsi_enabled" not in er.shadow_allow_list()
    assert not er.shadow_allow_list() & er.deny_list()
    entry = NIGHT["tuning_amendment"]
    for words in ("names every key a prod profile pins, floors or caps, except one,",
                  "One key that a prod profile floors stays on the shadow allow-list and is NOT on the "
                  "deny list, named with its reason in `eod_review.PINNED_KEYS_THE_REVIEW_MAY_TUNE`"):
        assert words in entry, words
    assert "Two keys are on both lists on purpose" not in entry
    assert "except one that stays on the shadow allow-list" in NIGHT["review"]


def test_a_title_said_paper_account_only_when_nothing_pins_it():
    """T13: "paper account only" in a title enforces nothing (the R4 entry's own lesson). The G2 and G4
    entries have no `*_PINNED` row for their constants, and say so in their bodies."""
    for name in ("money", "learn"):
        title = NIGHT[name][:420]
        assert "not locked to paper in code" in title, name
        assert "paper account only" not in title, name
        assert "**Not locked to paper in code, said plainly.**" in NIGHT[name], name


def test_small_inaccuracies_of_count_and_source_were_left_in_the_entries():
    """T15: three phrases the reviewer found loose."""
    assert "`long_term_max_fires_per_day` 1 still allows one entry a day" in NIGHT["long_term_rows"]
    five = NIGHT["five"]
    assert "the one pin of `PROD_PINNED` held to a true (other pin dictionaries hold a true too, for their own " \
           "switches)" in five
    assert "(0.15% when the chart passes, 0.30% otherwise: `drive_refire_min_move_change`)" in five
    assert "on each new 0.15% extension of a move" not in five
    from tbot import config as cfg
    assert cfg.DEFAULTS["drive_refire_min_move_change"] == 0.003
    assert cfg.DEFAULTS["drive_refire_min_move_change_when_chart_agrees"] == 0.0015
    for table in (cfg.LONG_TERM_SAME_DAY_PINNED, cfg.PAPER_LOSS_HALTS_PINNED):
        assert True in table.values()


def test_the_correction_and_the_float_were_written_as_measured_when_they_were_not_re_read():
    """T16: what this writer could not re-check from a clone is said so, and the R4 cooldown caveat is there."""
    chain = CHAIN_20
    for words in ("the log line the brief quotes says `not asking again for 60s`, and the R4 entry gives 30 s for "
                  "a first opening, so this would be a second opening in a row; not re-checked here",
                  "the longest start-to-start gap between 09:30 and 16:00 ET that day was 61 s",
                  "(the restart of 21:33 ET on 20 Nov is outside the session)",
                  "so the times and the 61 s are not re-measured here"):
        assert words in chain, words
    assert "confirmed by its refuter in `docs/research/gap-hunt-2026-11-20/refute-B.md`, and not re-measured here" \
        in FRIDAY_AMENDED
    assert (ROOT / "docs/research/gap-hunt-2026-11-20/refute-B.md").exists()
    assert "the branch `ll/p21-w2-money` fixes it and is not in this join" in NIGHT["review"]


def test_the_data4_entry_was_not_written():
    """DATA-4 (2027 FOMC rows, per-family macro alarm): the entry exists in section 4, names its real files and tests,
    says plainly that no BLS date was added, and gives the first refusal it changes."""
    start = CLAUDE.index("*Macro calendar 2027 and the per-family alarm (DATA-4, 21 Nov 2026)")
    entry = CLAUDE[start:CLAUDE.index("*Long-term strategy, 2026-10-27 (LONG-TERM)", start)]
    for words in ("\"start implementation\" (Fri 20 Nov 2026, 22:06:19 ET)", "Wed 17 Mar 2027 13:30 ET",
                  "Not added: any CPI or jobs-report date for 2027", "from 08:30:00 on Fri 4 Dec 2026",
                  "Not locked to paper in code"):
        assert words in " ".join(entry.split()), words
    for path in ("src/tbot/data/events.py", "tests/test_macro_calendar.py",
                 "tests/test_macro_schedule_running_out_had_no_coverage_check.py", "tests/test_event_calendar.py",
                 "tests/test_calendar_coverage_check_had_no_caller_in_the_trading_loop.py"):
        assert f"`{path}`" in entry and (ROOT / path).exists(), path
    for name in ("test_fomc_rows_silenced_the_cpi_calendar_alarm", "test_fomc_rows_silenced_the_jobs_calendar_alarm",
                 "test_the_two_family_alarm_sentence_fits_in_a_refusal_row"):
        assert name in entry
        assert any(name in f.read_text() for f in (ROOT / "tests").glob("test_*.py")), name


# ---------------------------------------------------------------------------------------------
# Wave 2 (21 Nov 2026): the entries, the amendments to the wave-1 entries, and the rollback sentence.
# ---------------------------------------------------------------------------------------------
def _files_of(clone: pathlib.Path, commits) -> set[str]:
    out: set[str] = set()
    for sha in commits:
        out |= set(_in(clone, "show", "--name-only", "--format=", sha).stdout.split())
    return out


def test_wave_two_taken_out_did_not_leave_the_wave_one_tree(throwaway_clone):
    """The paragraph "Rollback orders of the night build" says: take wave 2 out first, then the wave-1 orders apply
    (they are tested on `c621dc5e`). Proved here: the whole-wave order applied to the wave-2 head that went live
    (`W2_LIVE_HEAD`) leaves every path that differs from `c621dc5e` among the paths changed after the wave-2 join head
    (the CLAUDE.md step's own text and tests, and the docs), and no wave-1 order touches any of them. A revert reads
    only the paths its commit touches, so each wave-1 order then applies as it does on `c621dc5e`. (On a later head,
    wave 3 comes out first; the wave-3 join, 22 Nov 2026, moved this proof from HEAD to `W2_LIVE_HEAD`.)"""
    clone, head = throwaway_clone
    whole = ROLLBACKS["w2_note"][0]
    assert whole.base == W2_LIVE_HEAD, whole.base
    try:
        ok, why = _try_revert(clone, head, whole)
        assert ok, f"the whole of wave 2 did not revert on {whole.base}: {why}"
        left = set(_in(clone, "diff", "--name-only", NIGHT_21_BASE).stdout.split())
        after_join = set(_in(clone, "diff", "--name-only", W2_JOIN_HEAD, whole.base).stdout.split())
        assert left <= after_join, f"wave 2 taken out left other paths than the wave-1 head's: {sorted(left - after_join)}"
        night_commits: list[str] = []
        for revs in ROLLBACKS.values():
            for rev in revs:
                if rev.base != NIGHT_21_BASE:
                    continue
                night_commits += list(rev.commits)
                if rev.after:
                    night_commits += _in(clone, "rev-list", "--no-merges", *rev.after.split()).stdout.split()
        touched = _files_of(clone, sorted(set(night_commits)))
        assert len(touched) > 50, len(touched)
        assert not (touched & left), f"a wave-1 order touches a path this step changed: {sorted(touched & left)}"
    finally:
        _reset(clone, head)
    # The one commit left out of the range: its change is already in the wave-1 head.
    assert _in(clone, "diff", "--quiet", "2505a1bd", NIGHT_21_BASE, "--", "tests/ui7_routes.py").returncode == 0


def test_the_rollback_note_did_not_say_where_the_wave_one_orders_were_tested():
    note = NIGHT["w2_note"]
    for words in ("were tested on `c621dc5e`, the wave-1 head that went live",
                  "take wave 2 out first, then these orders apply",
                  "`git rev-list --no-merges c621dc5e..18cc8241 ^2505a1bd`", "that leaves the tree of `c621dc5e`",
                  "`2505a1bd` is left out because `c621dc5e` already holds its change",
                  "The wave-2 entries' own orders were tested on the wave-2 join head"):
        assert words in note, words
    assert all(rev.base == NIGHT_21_BASE for name, revs in ROLLBACKS.items() if not name.startswith(("w2_", "w3_"))
               for rev in revs)
    assert all(rev.base == W2_LIVE_HEAD for name, revs in ROLLBACKS.items() if name.startswith("w2_") for rev in revs)


def test_a_wave_two_entry_left_out_the_words_of_21_nov():
    """Each wave-2 entry quotes his words of 21 Nov exactly, with their Eastern time, and says the readings."""
    for name in W2_LEADS:
        entry = NIGHT[name]
        for key in W2_STANDARD:
            words, stamp = QUOTES[key]
            assert f'"{words}"' in entry, f"{name}: {key} is not quoted exactly"
            assert stamp.split(" ")[1] + " ET" in entry, f"{name}: {stamp} is missing"
        for words in ("**Wave 2 (21 Nov 2026).**", "joined at `18cc8241`", "He named no row of this group",
                      "are read as: finish wave 2", "**Not locked to paper in code, said plainly",
                      "Each order was applied to a clean copy of the join head",
                      "**What the verifier"):
            assert words in entry, f"{name}: {words}"


def test_a_wave_two_entry_was_filed_under_the_wrong_section():
    at = CLAUDE.index
    assert at("- **Log lines that a reader parses") < at(W2_LEADS["w2_schema"][0]) < at("## 3. The model boundary")
    assert at(FIVE_LEAD) < at(W2_LEADS["w2_money"][0]) < at("- **Account state is recomputed")
    assert at(LEARN_LEAD) < at(W2_LEADS["w2_records"][0]) < at(W2_LEADS["w2_learn"][0]) \
        < at("## 6. Failure and resilience")
    assert at(PAGE_LEAD) < at(W2_LEADS["w2_page"][0]) < at("## 8. Honesty")
    assert at("**Two notes on citations (21 Nov 2026).**") < at("**Rollback orders of the night build") \
        < at("## 1. Time and dates")


def test_the_schema_entry_did_not_say_what_the_first_boot_sends_to_the_shared_postgres():
    """His line 1 (21 Nov 19:00:26 ET): the hold is empty, so the first boot after the wave-2 restart creates the four
    tables and the index there and sends nine ALTERs. The entry says so, and the code agrees."""
    from tbot.storage import db, postgres

    held = postgres.HELD_BACK_FROM_SHARED_DATABASE
    # Wave 3 (22 Nov 2026): schema v24 re-arms the hold from ITS lists only; wave 2's objects stay released, which is what
    # this entry's first-boot sentence says. The entry carries a dated amendment that says so (pinned below).
    v23_tables = set(db.V23_NEW_TABLES)
    v23_columns = {(table, column) for table, column, *_rest in db.V23_NEW_COLUMNS}
    assert not (held.tables & v23_tables) and not (held.columns & v23_columns), "a wave-2 object is held again"
    assert held.tables == frozenset(db.V24_NEW_TABLES)
    assert held.columns == frozenset((table, column) for table, column, _decl in db.V24_NEW_COLUMNS)
    assert len(db.V23_NEW_TABLES) == 4 and len(db.V23_NEW_COLUMNS) == 9
    entry = NIGHT["w2_schema"]
    for words in ("holds for wave 2's objects only", "Schema v24 re-arms the hold from its own lists",
                  "the four v23 tables, the index and the nine columns stay released"):
        assert words in entry, words
    words1, stamp1 = QUOTES["21 Nov 19:00:26 lines 1 and 12"]
    for words in (f'{stamp1.split(" ")[1]} ET: "{words1}"',
                  "**The first boot after the wave-2 restart creates 4 tables and 1 index in the shared Postgres**",
                  "**and sends 9 ALTERs**", "`chain_summary` 2, `gex_levels` 2, `news_item` 3, `macd_rsi_bar` 2",
                  "`HeldBack(frozenset(), frozenset())`", "`b0165a08` (the hold comes back",
                  "does NOT remove what a boot already created or added there",
                  "`test_a_real_reconnect_resumed_the_schema_without_the_hold`"):
        assert words in entry, words
    for table in db.V23_NEW_TABLES:
        assert f"`{table}`" in entry, table


def test_the_gr5_step_in_the_learn_entry_was_not_the_verified_script():
    """GR-5 option A moved to the wave-2 go-live. The entry holds the verified script's logic line for line, its
    order of steps, and the verifier's note on the environment."""
    entry = NIGHT["w2_learn"]
    for line in ("BREAK = dt.datetime(2026, 11, 19, 11, 18, 23, tzinfo=dt.UTC)",
                 "conn = connect_configured(load_config())", "migrate(conn)",
                 'version, started = tp.current_parameter_version(conn, "long_term")',
                 "if started is not None and started >= BREAK:",
                 'conn, "long_term", now=BREAK,',
                 "print(new_version, tp.current_parameter_version(conn, \"long_term\"))",
                 "Expected output: `2 (2, datetime.datetime(2026, 11, 19, 11, 18, 23, tzinfo=datetime.timezone.utc))`",
                 "**Run it with the bot's own environment**", "(verifier note N3)",
                 "before the go-live restart and before any `config_sync --set`",
                 "never insert a second row at the break by hand",
                 "29 rows to 15, 17 independent windows to 7, and the council's 9 days to 2"):
        assert _flat(line) in entry, line
    from tbot.learning import tier_promotion as tp
    assert callable(tp.bump_parameter_version) and callable(tp.current_parameter_version)


def test_the_ladder_edge_was_said_to_revert_alone():
    """`web/api.py` imports `EDGE_TOLERANCE` from `tbot.risk.exits` (hunk H-M1), so LADDER-EDGE's commit cannot be
    reverted alone without leaving the dashboard unable to import. The harness applies text, not imports, so the
    entry must say it."""
    api = _source("src/tbot/web/api.py")
    head = api[api.index("from tbot.risk.exits import ("):]
    assert "EDGE_TOLERANCE" in head[:head.index(")")]
    entry = NIGHT["w2_money"]
    for words in ("LADDER-EDGE does NOT revert alone",
                  "`src/tbot/web/api.py` imports `EDGE_TOLERANCE` from `tbot.risk.exits` since hunk H-M1",
                  "`090b1360` alone leaves the dashboard unable to import"):
        assert words in entry, words


def test_the_rules8_entry_named_the_weekend_test_by_its_old_name():
    """W2-MONEY M-8 (c) renamed the test RULES-8's note 4 named. The old name stays in the record without code marks,
    with a bracket, and the amendment names the two tests that exist."""
    bars = NIGHT["bars"]
    assert "`test_the_fallback_judged_the_weekend_on_the_bars_own_eastern_day`" not in bars
    assert ("test_the_fallback_judged_the_weekend_on_the_bars_own_eastern_day [renamed on 21 Nov 2026: see the "
            "amendment at the end of this entry]") in bars
    for name in ("test_a_friday_evening_and_a_saturday_morning_bar_were_outside_the_fallback_window",
                 "test_the_weekend_fallback_test_could_not_fail"):
        assert f"`{name}`" in bars
        assert f"def {name}(" in _source("tests/test_bar_regular_session_follows_the_exchange_calendar.py")


def test_a_wave_one_sentence_wave_two_made_false_was_left_without_an_amendment():
    """Each wave-1 sentence that wave 2 made false keeps its words as the record, and a dated amendment follows."""
    from tbot.paper_trading.risk import long_term_exits

    assert hasattr(long_term_exits, "EDGE_TOLERANCE")
    review = NIGHT["review"]
    assert "[It joined on 21 Nov 2026 in wave 2: see the amendment at the end of this entry.]" in review
    assert "*Amended 21 Nov 2026 (wave 2, W2-RECORDS R-6 and W2-MONEY M-1;" in review
    assert "*Amended 21 Nov 2026 (wave 2, W2-MONEY M-2; the W2-MONEY entry below).*" in NIGHT["money"]
    assert "*Amended 21 Nov 2026 (wave 2, W2-LEARN; the W2-LEARN entry below).*" in NIGHT["learn"]
    assert "*Amended 21 Nov 2026 (wave 2, W2-PAGE P-2 and W2-MONEY M-4;" in NIGHT["page"]
    assert "*Amended 21 Nov 2026 (wave 2, W2-SCHEMA D7 and W2-LEARN;" in NIGHT["polite"]
    assert "*Amended 21 Nov 2026 (wave 2, W2-LEARN; the W2-LEARN entry in section 5).*" in NIGHT["small"]
    assert "*Amended 21 Nov 2026 (wave 2, W2-MONEY M-4, GA-B1;" in NIGHT["log_pointer"]
    for lead in ("*Amended 21 Nov 2026 (wave 2, W2-MONEY M-6;", "*Amended 21 Nov 2026 (wave 2, W2-PAGE P-15;",
                 "*Amended 21 Nov 2026 (wave 2, W2-MONEY PAPER-5;", "*Amended 21 Nov 2026 (wave 2, W2-MONEY M-9 and W2-PAGE P-2;"):
        assert CLAUDE.count(lead) == 1, lead
    assert "def long_term_exit_snapshots(" in _source("src/tbot/engine.py")
    assert "def long_term_exit_snapshot(" not in _source("src/tbot/engine.py")


# ---------------------------------------------------------------------------------------------
# Wave 3 of the night build (21-22 Nov 2026): W3-CAL, W3-PAGE, W3-R17, W3-LEARN, W3-REVIEW, W3-SCHEMA,
# W3-HELDREAD (row 19 and F-N4 step 1), W3-DRIVELOCK and W3-MONEY-A (R22 and the gate-first record), joined on
# `ll/p21-w3-join` at `1f6f7de2`. One entry per group (two for W3-HELDREAD and W3-MONEY-A, and a working-practice
# bullet for W3-DRIVELOCK's data folder), in the section of its subject, each with the wave-3 words. Their revert
# orders are applied on `W3_JOIN_HEAD`, where they were tried; the CLAUDE.md step's own commits come after it.
# ---------------------------------------------------------------------------------------------
W3_JOIN_HEAD = "1f6f7de2"
W3_LEADS = {
    "w3_timing": ("- **Webull chain timing record (F-N4 step 1, W3-HELDREAD item 2", "## 3. The model boundary"),
    "w3_schema": ("- **Schema v24: the candidate key holds the contract, the gate-first table", "## 3. The model boundary"),
    "w3_cal": ("- **The Tesla calendar past 28 Jan 2027, the monthly expiry label", "## 5. Learning integrity"),
    "w3_r17": ("- **R17 same-day for every Tesla report on paper, and a `long_term` lot opened today",
               "## 5. Learning integrity"),
    "w3_r22": ("- **One side: no opposite-side `long_term` lot while one is held (LONG-TERM-ONE-SIDE, R22",
               "## 5. Learning integrity"),
    "w3_gate_first": ("- **The gate-first picker, in shadow (LONG-TERM-GATE-FIRST-SHADOW", "## 5. Learning integrity"),
    "w3_held": ("- **Held read through a timeout-only pause (HELD-READ-THROUGH-PAUSE", "## 5. Learning integrity"),
    "w3_money_b": ("- **A fresh price before a `long_term` buy, and one re-send after a cancel (LONG-TERM-ENTRY-READ",
                   "## 5. Learning integrity"),
    "w3_learn": ("- **The rule loop's wave 3: `macd_rsi@base` follows the live shadow rows", "## 6. Failure and resilience"),
    "w3_review": ("- **The daily review process: a change ledger, a 10-day look-back, one applier",
                  "## 6. Failure and resilience"),
    "w3_drive_lock": ("- **opening_drive lock: a path judged at 30 windows or more and refused stays refused",
                      "## 6. Failure and resilience"),
    "w3_page": ("- **Server strings are drawn as text, never as markup; an unknown tier age is unknown",
                "## 8. Honesty"),
    "w3_data_dir": ("- **State and report files are written only under the configured data folder (DATA-DIR",
                    "# Working with BMAD"),
}
W3_SECTION = {"w3_timing": "## 2. Data honesty", "w3_schema": "## 2. Data honesty", "w3_cal": "## 4. Risk and money",
              "w3_r17": "## 4. Risk and money", "w3_r22": "## 4. Risk and money", "w3_gate_first": "## 4. Risk and money",
              "w3_held": "## 4. Risk and money", "w3_money_b": "## 4. Risk and money", "w3_learn": "## 5. Learning integrity",
              "w3_review": "## 5. Learning integrity", "w3_drive_lock": "## 5. Learning integrity",
              "w3_page": "## 7. Interface", "w3_data_dir": "## Working practice"}
for _name, (_lead, _end) in W3_LEADS.items():
    NIGHT[_name] = _entry(_lead, section_end=_end)
QUOTES.update({
    "21 Nov 18:28:57 remaining stuff": (
        "Apart from it, whatever you have told, everything is good. You can start on the remaining stuff.",
        "2026-11-21 18:28:57"),
    "21 Nov 19:54:12 all advice": ("Whatever I told you, yes, can you start working on it right now? Use max agents.",
                                   "2026-11-21 19:54:12"),
    "21 Nov 19:55:28 research first": (
        "Before you start building each feature, do a detailed research upstream and downstream.",
        "2026-11-21 19:55:28"),
    "21 Nov 20:01:05 confident": ("once ur confident start until all are done", "2026-11-21 20:01:05"),
    "22 Nov 02:29:56 bottle": ("Try completing bottle. I have approved and everything.", "2026-11-22 02:29:56"),
    "21 Nov 19:47:11 every report": (
        "anyway we look at all the values right it shouldnt stop trading it have to trade whateevr it is",
        "2026-11-21 19:47:11"),
    "21 Nov 19:26:28 after the close": (
        "So why can't we do that same thing after the market closes? Why do we need to do three different times?",
        "2026-11-21 19:26:28"),
    "21 Nov 19:32:22 go with that": ("Yeah, that should be good. Yeah, go with that. And fix it. It should be good.",
                                     "2026-11-21 19:32:22"),
    "21 Nov 19:40:04 traded or not": ("every day check if traded or not if not change rules", "2026-11-21 19:40:04"),
    "21 Nov 19:44:20 not stopping": (
        "So give me another shadow that if you're doing it in the shadow, then you have to update the parameters "
        "and rerun it again. Not stopping it.", "2026-11-21 19:44:20"),
    "21 Nov 19:11:30 too much": ("I think this is too much, right? I think this is spending $100 is too much",
                                 "2026-11-21 19:11:30"),
    "21 Nov 18:28:57 the table": (
        "And can you add update the table and start on the remaining things? and what all you need my approval. Once you "
        "update everything, have it in this thing and give me line by line so that I can talk and I can approve it. I can "
        "understand more on this and approve it.", "2026-11-21 18:28:57"),
    "21 Nov 18:28:57 held rows": (
        "Just hold on to 20th. Don't approve it yet. I'll let you know. I'm not sure on the 46th as well, wait for it.",
        "2026-11-21 18:28:57"),
})
W3_STANDARD = ("21 Nov 18:28:57 remaining stuff", "21 Nov 19:54:12 all advice", "21 Nov 19:55:28 research first",
               "21 Nov 20:01:05 confident", "21 Nov 23:33:15 continue", "22 Nov 02:29:56 bottle")
W3_STANDARD_ENTRIES = tuple(name for name in W3_LEADS if name != "w3_data_dir")

ROLLBACKS.update({
    "w3_cal": [Revert(("9e75e591", "7c15441f", "d5fbf1a8", "46a64d92", "ddc5ada3", "68594808", "1ce58703", "1f6f7de2",
                       "49a9923d", "702de0ea", "8f43f800", "57b4b382", "50885d01", "6b43e8d2", "2697dce8", "7841c9b8",
                       "bdf7758f", "5b5b8838", "ffa0f1ed", "c2438208", "126d7090", "86d007c5")),
               Revert(("9e75e591", "7c15441f", "d5fbf1a8", "ddc5ada3", "1ce58703", "8f43f800", "57b4b382", "6b43e8d2",
                       "2697dce8", "7841c9b8", "bdf7758f", "126d7090")),
               Revert(("1f6f7de2", "49a9923d", "702de0ea", "50885d01", "5b5b8838", "c2438208")),
               Revert(("ffa0f1ed",)), Revert(("86d007c5",))],
    "w3_r17": [Revert(("9e75e591", "7c15441f", "d5fbf1a8", "46a64d92", "ddc5ada3", "68594808", "1ce58703")),
               Revert(("9e75e591", "7c15441f", "d5fbf1a8", "ddc5ada3", "1ce58703")),
               Revert(("7c15441f", "d5fbf1a8", "46a64d92", "68594808"))],
    "w3_r22": [Revert(("1f6f7de2", "c26ac926", "58e98316", "5f454a19", "32996893", "00b15ecc", "14c45a9b", "a7a17a0a"))],
    "w3_held": [Revert(("7a9ec8e0", "7997051a", "d6226c9c", "8165b8ab", "79b5765f", "e5ccbb33", "e386d6f3", "ee6a04df",
                        "5439defe", "6f0f63b5", "6f34e8e8", "efb1c2bf"))],
    "w3_learn": [Revert(("1f6f7de2", "e3e98f72", "49a9923d", "702de0ea", "6da13734", "cb1c8d37", "caf09bce", "d211449a",
                         "ac6bd0af", "0624efe3", "14c45a9b", "322c3a56", "e06057c5", "4189b7b4", "19e4a0b6", "afa9b511"))],
    "w3_review": [Revert(("9ede451b", "2b1b45ac", "cc94c17d", "19d551ea", "fdea1b28", "e0b892ee", "c9785fcb", "65b324e7",
                          "ad068c6d", "52d24ee5", "4b7c96de", "90cee8ed", "adeb7235", "5edc88ee", "c39cb2a7", "8be0be03",
                          "d2f79084", "58088793", "9fd4aece", "fab5be8b", "3b7939db", "2fd31f26"))],
    "w3_schema": [Revert(("d5cda2cd", "30f619b3", "5374ec15", "25ea9382", "9f35e8ac", "399c6d12", "4bac94e8")),
                  Revert(("399c6d12",))],
    "w3_drive_lock": [Revert(("2dc9bb63", "8c468295", "d07eb5ef", "2adb3ee3", "f8d76e95", "490f1303")),
                      Revert(("e99ebbc8", "3e05fd42", "2dc9bb63", "eebc5dd4", "8c468295", "d07eb5ef", "2adb3ee3",
                              "c0d550c3", "21a6a057", "dfd38af3", "f8d76e95", "89d9f640", "7ae9038a", "490f1303"))],
    "w3_page": [Revert(("49424939", "98e31e5a", "112eb027", "67ccb3f1", "c4b18094", "fcdebd0b", "c1a9be05", "25f1afcf")),
                Revert(("49424939", "98e31e5a", "c4b18094", "25f1afcf")), Revert(("67ccb3f1", "c1a9be05")),
                Revert(("112eb027", "fcdebd0b"))],
})
ROLLBACKS = {name: ([dataclasses.replace(rev, base=W3_JOIN_HEAD) for rev in revs] if name.startswith("w3_") else revs)
             for name, revs in ROLLBACKS.items()}
# W3-MONEY-B (plan row 16) joined after `1f6f7de2`; its orders were tried on its own join head.
W3B_HEAD = "729ba67d"
ROLLBACKS["w3_money_b"] = [
    Revert(("729ba67d", "bc1811c4", "e8620a6e", "9c7ed8e4", "57f842bf", "52cd8985", "e2e4f294", "00fb7330", "7b3f7247",
            "693efd08", "8e63b7ee", "ada7943c", "4478b763", "dcf05dbc", "dd63c921", "33d1f219", "7c16d72f", "fc6e4c81"),
           base=W3B_HEAD),
    Revert(("e8620a6e", "9c7ed8e4", "57f842bf"), base=W3B_HEAD)]
WRONG_ORDERS = (
    *WRONG_ORDERS,
    # Wave 3, on the wave-3 join head: orders that a hand-off or an older entry states and that conflict there.
    Revert(("6b43e8d2", "2697dce8", "7841c9b8", "bdf7758f", "126d7090"), base=W3_JOIN_HEAD),  # CAL 6a (R9), before N1
    Revert(("c2438208", "5b5b8838"), base=W3_JOIN_HEAD),                                  # CAL 6b, before R7
    Revert(("d5fbf1a8", "46a64d92", "ddc5ada3", "68594808", "1ce58703"), base=W3_JOIN_HEAD),  # R17, before 7c15441f
    Revert(("32996893", "14c45a9b", "a7a17a0a"), base=W3_JOIN_HEAD),                      # R22 alone (app.py)
    Revert(("1f6f7de2", "58e98316", "5f454a19", "00b15ecc"), base=W3_JOIN_HEAD),          # gate-first alone (app.py)
    Revert(("4bac94e8",), base=W3_JOIN_HEAD),                                             # S3-0 alone
    Revert(("db886661",), base=W3_JOIN_HEAD),                                             # G5 RULES-1 on the wave-3 head
    Revert(("9532b3ca",), base=W3_JOIN_HEAD),                                             # G4 RULES-3 on the wave-3 head
)


def test_a_wave_three_entry_left_out_the_words_of_21_and_22_nov():
    """Each wave-3 entry quotes the wave-3 words exactly, with their Eastern time, says they are readings, and carries a
    Not claimed, a Rollback, a Files and a Tests line."""
    for name in W3_STANDARD_ENTRIES:
        entry = NIGHT[name]
        for key in W3_STANDARD:
            words, stamp = QUOTES[key]
            assert f'"{words}"' in entry, f"{name}: {key} is not quoted exactly"
            assert stamp.split(" ")[1] + " ET" in entry, f"{name}: {stamp} is missing"
        for words in ("**Wave 3 (21-22 Nov 2026).**", "joined on `ll/p21-w3-join` at `1f6f7de2`",
                      "**Readings, said plainly.**", "No gate was skipped", "Not claimed", "Rollback", "Files: `",
                      "Tests"):
            assert words in entry, f"{name}: {words}"
        low = entry.lower()
        assert "not locked to paper in code" in low or "paper only, and enforced" in low, f"{name}: no profile line"


def test_a_wave_three_entry_was_filed_under_the_wrong_section():
    for name, (lead, _end) in W3_LEADS.items():
        at = CLAUDE.index(lead)
        section = W3_SECTION[name]
        begin = CLAUDE.index(section)
        later = [CLAUDE.index(h, begin + 1) for h in ("\n## ", "\n# ") if CLAUDE.find(h, begin + 1) != -1]
        assert begin < at < min(later), f"{name} is not under {section}"


def test_a_group_quotation_of_wave_three_was_left_out():
    """The words each group rests on, quoted where its entry relies on them."""
    needs = {"w3_r17": ("21 Nov 19:47:11 every report",),
             "w3_review": ("21 Nov 19:26:28 after the close", "21 Nov 19:32:22 go with that",
                           "21 Nov 19:40:04 traded or not", "21 Nov 19:44:20 not stopping"),
             "w3_page": ("21 Nov 19:11:30 too much",)}
    for name, keys in needs.items():
        for key in keys:
            words, stamp = QUOTES[key]
            assert f'"{words}"' in NIGHT[name], f"{name}: {key}"
            assert stamp.split(" ")[1] + " ET" in NIGHT[name], f"{name}: {stamp}"


def test_a_coordinator_reading_was_written_as_his_decision():
    """Four choices of wave 3 are the coordinator's readings for the operator to confirm; each entry says so."""
    assert "**Option B, the coordinator's reading for him to confirm in the morning:**" in NIGHT["w3_review"]
    assert "`rule_review.TRIAL_ROWS_PROTECTED_FOR_EVER`" in NIGHT["w3_review"]
    assert "This is the coordinator's reading of section 2, for the operator to confirm." in NIGHT["w3_drive_lock"]
    assert "**The deleted-pair case is his question:**" in NIGHT["w3_drive_lock"]
    assert "are the coordinator's readings for the operator to confirm." in NIGHT["w3_held"]
    from tbot.research import rule_review

    assert rule_review.TRIAL_ROWS_PROTECTED_FOR_EVER is False


def test_the_rollback_note_did_not_say_take_wave_three_out_first():
    note = NIGHT["w2_note"]
    for words in ("Since the wave-3 join (22 Nov 2026) the harness applies them to `04a39e66`",
                  "**With wave 3 joined, take wave 3 out first:**",
                  "`git rev-list --no-merges 04a39e66..1f6f7de2`",
                  "`git checkout 04a39e66 -- docs/rules-daily/README.md`",
                  "The wave-3 entries' own orders were tested on the wave-3 join head `1f6f7de2`."):
        assert words in note, words
    assert all(rev.base == W3_JOIN_HEAD for name, revs in ROLLBACKS.items()
               if name.startswith("w3_") and name != "w3_money_b" for rev in revs)
    assert all(rev.base == W3B_HEAD for rev in ROLLBACKS["w3_money_b"])
    assert "W3-MONEY-B (row 16) joined after `1f6f7de2`: take it out first" in note


def test_wave_three_taken_out_did_not_leave_the_wave_two_tree(throwaway_clone):
    """The rollback note says: take wave 3 out first (`git rev-list --no-merges 04a39e66..1f6f7de2`, newest first), then
    restore `docs/rules-daily/README.md` from `04a39e66`; that leaves the tree of the wave-2 head that went live."""
    clone, head = throwaway_clone
    whole = Revert((), after=f"{W2_LIVE_HEAD}..{W3_JOIN_HEAD}", base=W3_JOIN_HEAD)
    try:
        ok, why = _try_revert(clone, head, whole)
        assert ok, f"wave 3 did not revert on {W3_JOIN_HEAD}: {why}"
        left = set(_in(clone, "diff", "--name-only", W2_LIVE_HEAD).stdout.split())
        assert left == {"docs/rules-daily/README.md"}, sorted(left)
        assert _in(clone, "checkout", W2_LIVE_HEAD, "--", "docs/rules-daily/README.md").returncode == 0
        assert _in(clone, "diff", "--quiet", W2_LIVE_HEAD).returncode == 0
    finally:
        _reset(clone, head)


def test_a_wave_two_or_wave_one_sentence_wave_three_made_false_was_left_without_an_amendment():
    """Each older sentence that wave 3 made false keeps its words as the record, and a dated amendment follows."""
    checks = {
        "w2_schema": ("Since his yes the hold is empty", "*Amended 22 Nov 2026 (wave 3, W3-SCHEMA;"),
        "w2_money": ("one microsecond later per lot already on the key", "*Amended 22 Nov 2026 (wave 3, W3-SCHEMA S3-1;"),
        "small": ("RULES-1 `db886661`", "*Amended 22 Nov 2026 (wave 3).* (1) \"RULES-1 `db886661`\""),
        "learn": ("RULES-3 `9532b3ca`", "On the wave-3 head `9532b3ca` alone CONFLICTS"),
    }
    for name, (old, amendment) in checks.items():
        entry = NIGHT[name]
        assert old in entry and amendment in entry, (name, amendment)
        assert entry.index(old) < entry.index(amendment), name
    cost = _flat(CLAUDE[CLAUDE.index("- **Cost gates everything.**"):CLAUDE.index("- **`long_term` sells every lot")])
    for old, amendment in (
            ("On today's calendar the rows change no allow/refuse minute at all",
             "*Amended 22 Nov 2026 (wave 3: W3-CAL and W3-R17; their entries below in this section):*"),
            ("a later report gets the full blackout until the operator renews it",
             "*Amended 22 Nov 2026 (wave 3, R17-EVERY-REPORT; the entry \"R17 same-day for every Tesla report\""),
            ("WITHOUT the same-day-close exemption R17-SAME-DAY gives other proposers",
             "*Amended 22 Nov 2026 (wave 3, R17-EVERY-REPORT item 2):*"),
            ("every other strategy's lot (the shared ladder, including its optional rungs, is untouched",
             "*Amended 22 Nov 2026 (wave 3, row 19;")):
        assert old in cost and amendment in cost, amendment
        assert cost.index(old) < cost.index(amendment), amendment


def test_the_schema_v24_rollback_caveat_and_go_live_check_were_left_out():
    entry = NIGHT["w3_schema"]
    for words in ("**a rollback of wave 3 after its go-live leaves the parameter-candidate record off until v24 is undone "
                  "by hand or wave 3 returns.**",
                  "`schema v24: strategy_parameter_candidate rebuilt with the contract in its unique key; N row(s) kept`",
                  "**His yes of 21 Nov 19:00:26 ET", "is HELD from the shared Postgres until he says yes**"):
        assert words in entry, words
    db_text = _source("src/tbot/storage/db.py")
    assert 'log.warning("schema v24: %s rebuilt with the contract in its unique key; %d row(s) kept"' in db_text
    from tbot.storage import postgres

    assert postgres.STAGE_BUDGET_S == 21.0 and "raise `STAGE_BUDGET_S` from 21.0 to 22.0" in entry


def test_a_wave_three_go_live_check_was_left_out():
    """The checks of the first boot after the wave-3 restart, each in its entry."""
    assert "no `drive lock: ERROR`" in NIGHT["w3_drive_lock"] or "does not start `drive lock: ERROR`" in NIGHT["w3_drive_lock"]
    assert "`lock_unreadable` reads None" in NIGHT["w3_drive_lock"]
    assert "**Go-live check:**" in NIGHT["w3_schema"]
    assert "report_long_term_one_side" in _source("src/tbot/learning/long_term_entry_boot.py")
    assert "LONG_TERM_ONE_SIDE_ROLLBACK" in NIGHT["w3_r22"]


def test_the_row16_entry_left_out_its_verdict_history_or_what_its_amendments_say():
    """Row 16 (W3-MONEY-B): the words of his it rests on, the verdict history as it happened, what the order's quote fields
    now mean for the review's table, the 429 and 401/403 rule beside row 19, and the amendments it made necessary."""
    entry = NIGHT["w3_money_b"]
    for key in ("21 Nov 18:28:57 held rows", "21 Nov 18:28:57 the table"):
        words, _stamp = QUOTES[key]
        assert f'"{words}' in entry or words in entry, key
    for words in ("**The first independent\n  verification: NOT VERIFIED**".replace("\n  ", " "),
                  "**The re-verification: VERIFIED WITH NOTES**", "**The confirm at `e8620a6e`: VERIFIED**",
                  "The end-of-day review's \"cancels by quote age\" table", "**A 429 and a 401 or 403 on an entry read still reach "
                  "the shared machinery**", "`LONG_TERM_ENTRY_READ_PINNED` holds a prod profile at `off`",
                  "**The cost per buy in requests.**", "Without `bc1811c4` (the hunk)", "**Not claimed.**"):
        assert words in entry, words
    assert "Row 16's entry read (W3-MONEY-B, the entry below) does NOT inherit this" in NIGHT["w3_held"]
    assert "M3-3's entry read (row 16) goes through the same gate" not in NIGHT["w3_held"]
    assert "*Amended 22 Nov 2026 (wave 3, row 16" in NIGHT["money"]
    assert "*Amended 22 Nov 2026 (wave 3, row 16).* The review's \"cancels by quote age\" table" in NIGHT["review"]
    from tbot import config

    assert config.LONG_TERM_ENTRY_READ_PINNED == {"long_term_entry_read_mode": "off"}
