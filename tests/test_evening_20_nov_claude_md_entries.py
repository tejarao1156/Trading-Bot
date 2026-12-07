"""The CLAUDE.md entries written at the join of 20 Nov 2026, held to his words and to the code.

Four entries went in at the join: the Webull chain's 4/2 warm split, the fetched-at and carried
flag and the cost-capped warm window, with the read wall (N4) built and CUT (N5, N22 a, N23 P3,
N4 cut, section 2); the MACD/RSI
watcher without SPY and QQQ and its request wall (N13, N3b, section 2); the late-cycle line and the
after-tick budget (N2, N3a, section 2); and the Sell button's fast lane (N16 slice 1, section 4).
Four older texts gained a dated line and none was rewritten: the R4 sentence about the wait (a
correction), the 18 Nov warm-band entry and HELD-WATCH-ACT (pointers) and the section 7 Sell
paragraph (a pointer). The operator's words in them were copied from the session transcript on
20 Nov 2026 (each message compared with the JSONL by a script, character for character, whitespace
aside). His 10:23:57 ET answer is a tool result: the space the harness put inside its quotation
marks is left out.

These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie
every claim about a switch, a pin, a constant or a rollback to the code on the tree. The claims about
code of a group that is not joined yet wait for it: such a test is skipped and its reason names the
group. At the join head run this file with `-rs` and expect no skip. Each test is named after the
mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from tbot import config as cfg

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(lead: str, *, section_end: str) -> str:
    """From ``lead`` to the next top-level bullet (or the section's end), flattened."""
    begin = CLAUDE.index(lead)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index(section_end, begin)
    return _flat(CLAUDE[begin:min(x for x in (after, end) if x != -1)])


def _between(first: str, last: str) -> str:
    return _flat(CLAUDE[CLAUDE.index(first):CLAUDE.index(last)])


CHAIN = _entry("- **Webull chain, 20 Nov 2026:", section_end="## 3. The model boundary")
WATCHER = _entry("- **MACD/RSI watcher, 20 Nov 2026:", section_end="## 3. The model boundary")
LOOP = _entry("- **Loop timing, 20 Nov 2026:", section_end="## 3. The model boundary")
SELL = _entry("- **The Sell button sells within seconds", section_end="## 5. Learning integrity")
ENTRIES = {"chain": CHAIN, "watcher": WATCHER, "loop": LOOP, "sell": SELL}

R4 = _between("- **Webull chain concurrency (R4), 17 Nov 2026", "- **Webull chain, 18 Nov 2026")
NINE_B = _entry("- **Webull chain, 18 Nov 2026: the warm band reads", section_end="## 3. The model boundary")
HELD = _between("*Held-contract read at the exit stage, 2026-11-17 (HELD-WATCH-ACT)",
                "- **`long_term` sells every lot the day it is bought")
SECTION_7 = CLAUDE[CLAUDE.index("## 7. Interface"):CLAUDE.index("## 8. Honesty")]
SELL_PARAGRAPH = SECTION_7[SECTION_7.index("- **Apply, Reject and Sell, documented at last"):]
# The pointer ends at the next top-level bullet of section 7 (a later entry may follow it).
_POINTER_FROM = SELL_PARAGRAPH.index("*Amended 20 Nov 2026 (N16 slice 1")
_POINTER_TO = SELL_PARAGRAPH.find("\n- **", _POINTER_FROM)
SELL_POINTER = _flat(SELL_PARAGRAPH[_POINTER_FROM:_POINTER_TO if _POINTER_TO != -1 else None])

# Every quotation below is a whole message of his, or a stretch of one, on the day in its name
# (Eastern time). The text is what the transcript holds, typos included.
QUOTES = {
    '19 Nov 10:07 alerts': (
        'see shadow i see this error on dahborad plan to what is issue'
    ),
    '19 Nov 10:23 button': (
        'i dont see sell button in ui'
    ),
    '19 Nov 10:42 fix all those': (
        'i foiund some gaps fix all those and add to plan'
    ),
    '19 Nov 11:07 spy qqq': (
        "Can you do spy and qqq from this? I don't want that to trade for spy and qqq, "
        'right? Add to a plan, remove it. Research and add to a plan.'
    ),
    '19 Nov 11:18 unwanted hits': (
        "Can you check if you're doing unwanted hits apart from tsla? Or we are just "
        "using tsla, or spy qqq, are we using that as well? If you're using that, can "
        'you plan to remove them?'
    ),
    '19 Nov 11:24 safe restart': (
        'Can you do a detail the plan on removing these things? Once a plan, and make '
        "sure you're 100% sure it's ready to until you're 100% sure. Once done, let me "
        'know. We can start removing and do a safe restart.'
    ),
    '19 Nov 11:41 rate limits': (
        'So running spy and QQ causing the rate limits. Can you check on that?'
    ),
    '19 Nov 12:01 instant': (
        'and I observed that cell is taking around 1 minute to sell. That will change '
        'a lot of priority. It has to be instant. How can we do that? Can you add that '
        'to the plan as well? What all you think, just add the plan. So that once the '
        'market closes, then we can start working on it.'
    ),
    '19 Nov 13:19 same price': (
        'Can you check this might not be the data issue? Can you check, because after '
        'if the Tesla is not moving much and the prices might not change much, right? '
        'So you are seeing the same price, that might be one of the issue. You can '
        'check on that.'
    ),
    '19 Nov 13:23 really a data issue': (
        "Can you check if it's really a data issue? Can you check on this and can you "
        'do an internet research on why this is happening?'
    ),
    '19 Nov 14:06 all day': (
        "So you're saying that if we fix that, we'll be getting the data all day "
        'without any issues.'
    ),
    '19 Nov 14:09 post market close': (
        'Can you add this to the plan, that need to be go today evening, post market '
        'close? And do enough research on this, how do we fix this?'
    ),
    '20 Nov 10:23:57 complete all': (
        'complete all today and once done safe merge'
    ),
    '20 Nov 10:40 safe merge': (
        'do safe merge oif possiblwe'
    ),
    '20 Nov 11:54 safe merges': (
        'complete all and do safe merges'
    ),
}

# The Eastern time each quotation is given under. The transcript's UTC stamps minus five hours.
STAMPS = {
    "19 Nov 10:07 alerts": "10:07:09 ET",
    "19 Nov 10:23 button": "10:23:12 ET",
    "19 Nov 10:42 fix all those": "10:42:47 ET",
    "19 Nov 11:07 spy qqq": "11:07:28 ET",
    "19 Nov 11:18 unwanted hits": "11:18:29 ET",
    "19 Nov 11:24 safe restart": "11:24:23 ET",
    "19 Nov 11:41 rate limits": "11:41:46 ET",
    "19 Nov 12:01 instant": "12:01:30 ET",
    "19 Nov 13:19 same price": "13:19:09 ET",
    "19 Nov 13:23 really a data issue": "13:23:15 ET",
    "19 Nov 14:06 all day": "14:06:50 ET",
    "19 Nov 14:09 post market close": "14:09:52 ET",
    "20 Nov 10:23:57 complete all": "10:23:57 ET",
    "20 Nov 10:40 safe merge": "10:40:24 ET",
    "20 Nov 11:54 safe merges": "11:54:39 ET",
}

WHERE = {
    "19 Nov 10:07 alerts": (LOOP,),
    "19 Nov 10:23 button": (SELL,),
    "19 Nov 10:42 fix all those": (CHAIN, LOOP),
    "19 Nov 11:07 spy qqq": (WATCHER,),
    "19 Nov 11:18 unwanted hits": (WATCHER,),
    "19 Nov 11:24 safe restart": (WATCHER,),
    "19 Nov 11:41 rate limits": (WATCHER,),
    "19 Nov 12:01 instant": (SELL,),
    "19 Nov 13:19 same price": (CHAIN,),
    "19 Nov 13:23 really a data issue": (CHAIN,),
    "19 Nov 14:06 all day": (CHAIN,),
    "19 Nov 14:09 post market close": (CHAIN,),
    "20 Nov 10:23:57 complete all": (CHAIN, WATCHER, LOOP, SELL),
    "20 Nov 10:40 safe merge": (CHAIN, SELL),
    "20 Nov 11:54 safe merges": (CHAIN, SELL),
}

# A group's code is on this tree when its marker is in the file. Before the join the tests that tie a
# claim to that code are skipped, with the group named; the join head must run them all.
def _joined(path: str, marker: str) -> bool:
    try:
        return marker in (ROOT / path).read_text()
    except FileNotFoundError:
        return False


JOINED = {
    "G-chain": _joined("src/tbot/data/webull_chain.py", "priority_max_ask"),
    "G-spy": _joined("src/tbot/shadow_learning/research/macd_rsi_watcher.py",
                     "WATCHER_BARS_DEADLINE_S"),
    "G-loop": _joined("src/tbot/app.py", "LANE_POLL_S"),
    "G-page": _joined("src/tbot/web/static/index.html", "sellLaneBySymbol"),
}


def needs(group: str):
    return pytest.mark.skipif(not JOINED[group],
                              reason=f"{group} is not joined on this tree: run this at the join head")


def _source(path: str) -> str:
    return (ROOT / path).read_text()


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    """Each quoted stretch of his words is in the entry that relies on it, character for
    character. A paraphrase inside quote marks once reached this file as his words."""
    for name, words in QUOTES.items():
        for entry in WHERE[name]:
            assert words in entry, f"{name!r} is no longer quoted exactly where it is relied on"


def test_a_quotation_was_dated_with_the_wrong_clock():
    """His times are Eastern, from the transcript's UTC stamps minus five hours in November."""
    stamps = {
        "chain": ("10:42:47 ET", "13:19:09 ET", "13:23:15 ET", "14:06:50 ET", "14:09:52 ET",
                  "10:23:57 ET", "10:40:24 ET", "11:54:39 ET", "01:12:23 ET", "01:15 ET",
                  "10:15:45 ET", "10:20:19 ET", "10:43:14 ET", "14:07:16 ET", "13:51 ET"),
        "watcher": ("11:07:28 ET", "11:18:29 ET", "11:24:23 ET", "11:41:46 ET", "10:23:57 ET",
                    "11:07:04 ET"),
        "loop": ("10:07:09 ET", "10:42:47 ET", "10:23:57 ET", "10:15:45 ET", "11:07:04 ET"),
        "sell": ("12:01:30 ET", "10:23:12 ET", "10:23:57 ET", "10:40:24 ET", "11:54:39 ET",
                 "01:12:23 ET", "01:15 ET"),
    }
    for name, wanted in stamps.items():
        for stamp in wanted:
            assert stamp in ENTRIES[name], f"{name} entry: {stamp} is missing"


def test_a_quotation_was_given_under_another_messages_time():
    """Each quotation stands right after its own stamp (`10:42:47 ET: "..."`). His 10:23:57 ET words
    are an answer to a question, so there the stamp is followed by the question's description."""
    for name, words in QUOTES.items():
        for entry in WHERE[name]:
            if name == "20 Nov 10:23:57 complete all" and entry in (CHAIN, SELL):
                assert f'10:23:57 ET, his answer to the bot\'s 01:15 ET question of what his ' \
                       f'"startr" (01:12:23 ET) should do: "{words}"' in entry
            elif name == "19 Nov 10:07 alerts":
                assert "10:07:09 ET, under two dashboard alerts he pasted" in entry
                assert f'notice): "{words}"' in entry
            else:
                assert f'{STAMPS[name]}: "{words}"' in entry, f"{name!r} is not under {STAMPS[name]}"


def test_his_answer_to_a_question_was_written_as_a_message_he_typed():
    """His 10:23:57 ET words are the answer to a question the bot asked at 01:15 ET about his
    "startr" of 01:12:23 ET. The entries say so, and say the 20 Nov words are recorded in
    docs/BUILD-STATUS.md."""
    for name in ("chain", "sell"):
        entry = ENTRIES[name]
        assert "his answer to the bot's 01:15 ET question of what his \"startr\" (01:12:23 ET) " \
               "should do" in entry, name
        assert "\"In-session authorisations\" in `docs/BUILD-STATUS.md`" in entry, name
    assert "(a bare go, as the chain entry above reads it" in WATCHER
    assert "(a bare go, as the chain entry above reads it)" in LOOP


def test_a_bare_go_was_written_as_a_yes_to_decisions_it_does_not_take():
    """A bare go takes the plan's right-hand column. It does not build P1 and P2 (Q11), N15 (Q12),
    more warm requests (Q5), a fresh-picks rule (Q15) or the four open Sell questions (Q13)."""
    for words in ("His 10:23:57 ET answer is read as a bare \"go\"",
                  "It does NOT build N23 P1 and P2 (plan decision Q11)",
                  "It adds no warm requests (Q5), no fresh-picks rule for `long_term` (Q15) and no "
                  "30 s entry bound (Q16)",
                  "**Not built: N23 P1 and P2.**", "need his word (decision Q11), and a bare go "
                  "does not give it",
                  "The breaker, `held_hold_reason` and `tests/conftest.py` are untouched"):
        assert words in CHAIN, words
    for words in ("A bare go does not decide them, and none is built",
                  "pause on re-buying after a manual sale are the four open questions of Q13",
                  "N15, a give-back rung for `long_term`, is not built: a bare go does not take Q12"):
        assert words in SELL, words


def test_a_reading_was_written_as_his_word():
    """"fix all those" named no letter. The entries say the bot's reply of 10:43:14 ET read it as
    yes to A to E, G, H and the 9b split, and that this is a reading. His 14:06:50 ET words are a
    question, and the answer was no."""
    assert "That is a reading: he named no letter, and not N4 or N5" in CHAIN
    assert "The bot's reply at 10:43:14 ET read his words as yes to A to E, G, H and the warm split" \
        in CHAIN
    assert "His 14:06:50 ET words are a question, not an order. The bot answered no at 14:07:16 ET" \
        in CHAIN
    assert "That is a reading: he named neither N2 nor N3" in LOOP
    assert "\"cell\" is read as \"Sell\" (speech to text)" in SELL
    assert "\"It has to be instant\" is not a number" in SELL
    assert "He set no number" in SELL
    assert "\"I don't want that to trade for spy and qqq\" is read as: do not watch SPY and QQQ" \
        in WATCHER
    assert "**Phase 1 did not run:**" in WATCHER and "It is dropped" in WATCHER


def test_the_chain_entry_said_it_was_locked_to_paper_when_the_code_does_not_lock_it():
    """Neither the wall, the split nor the flag has a setting, a pin or a `TBOT_*` line. The entry
    says so, as the R4 entry does, and this holds the claim to config.py (which names none of the
    constants of any of the three entries or of the loop's lane)."""
    assert "**Not locked to paper in code, said plainly, as the R4 entry says of itself.**" in CHAIN
    assert "There is no settings-table row and no `TBOT_*` variable, and nothing in " \
           "`enforce_profile`, `PROD_PINNED` or `PROD_CEILINGS` reads them" in CHAIN
    assert "**Not locked to paper in code, said plainly.**" in WATCHER
    assert "**Not locked to paper in code, said plainly.**" in LOOP
    assert "(not locked to paper in code, said plainly: no row, no `TBOT_*` variable)" in SELL
    config_source = _source("src/tbot/config.py")
    for name in ("WARM_PRIORITY_BATCHES", "WATCHER_BARS_DEADLINE_S", "HISTORY_DEADLINE_FACTOR",
                 "MIN_REQUEST_ROOM_S", "TAIL_RESERVE_S", "TAIL_NETWORK_MIN_ROOM_S",
                 "TAIL_LOCAL_MIN_ROOM_S", "TAIL_MAX_CONSECUTIVE_SKIPS", "LATE_LINE_TOLERANCE_S",
                 "MIN_FORCED_STAGE_S", "LANE_POLL_S", "LANE_MIN_GAP_S", "LANE_MAX_READ_ATTEMPTS",
                 "LANE_MIN_ROOM_S", "LANE_LOCK_WAIT_S", "priority_max_ask"):
        assert name not in config_source, f"config.py now names {name}: the entries' claim is stale"


def test_the_r4_sentence_was_deleted_instead_of_corrected():
    """The wrong sentence stays, with a pointer, and a dated correction line follows the entry. The
    correction says the fix (N4) was cut and carried to Friday, and does not describe a wall as
    shipped."""
    sentence = ("The cycle waits at most the budget plus one request's worst case, as before "
                "(requests in flight overlap; each ends by its own read timeout).")
    assert sentence in R4
    assert sentence + " [This sentence is wrong. See the correction of 20 Nov 2026 at the end of " \
                      "this entry.]" in R4
    start = R4.index("*Correction, 20 Nov 2026 (N4, cut).*")
    correction = R4[start:]
    assert "is wrong for the code as it runs, and it stays here as the record of what was written " \
           "on 17 Nov" in correction
    assert "a DNS lookup has no timeout, a trickle of bytes never trips a read timeout, and a host " \
           "pause stops every thread" in correction
    assert "on 18 Nov at 15:03 ET one read took 103.9 s" in correction
    assert "It was cut from that night's build and is carried to Friday as plan row F-N4" in correction
    assert "Until it is built the sentence stays wrong and nothing bounds a read" in correction
    for shipped in ("now bounds the wait", "The wall that now", "what happens at it"):
        assert shipped not in correction, shipped
    assert R4.index(sentence) < start


def test_the_chain_entry_said_the_wall_shipped_when_it_was_cut():
    """N4 was built, verified twice and cut at 13:51 ET on 20 Nov (the integrator's decision). The
    entry describes only what joined, says N4 is not in the build, says why, and says the long reads
    are not fixed. Held to the code: no wall, no abandon logic and no header lane is on the tree."""
    for words in ("**N4, the read wall, was built, verified twice and CUT. It is not in this build.**",
                  "The first independent verifier's report reads NOT VERIFIED",
                  "The second reads VERIFIED WITH NOTES: both rules held, and the notes are the cost",
                  "the new code sent 90 requests to the hung host where R4 sends 36",
                  "because it has no back-off ladder there",
                  "An abandoned half-open probe closed the breaker optimistically, so the next read "
                  "sent 6 requests where R4 sends 0",
                  "The held-read and watch gates were released after a wall",
                  "**The integrator cut N4 at 13:51 ET on 20 Nov** (the integrator's decision, not "
                  "the operator's words) and carried it to Friday as plan row F-N4",
                  "the dispatcher still waits for its requests with no time limit",
                  "The 103.9 s read of 18 Nov at 15:03 ET, and the 126 s gap",
                  "between two cycles on 19 Nov at 11:06 ET",
                  "its cause was not traced), are NOT fixed by this build",
                  "Nothing in it bounds a read",
                  "The work is kept whole on the branch `ll/n-chain` (head `a2a08ba2`)",
                  "a 429 opens the reader's breaker for 900 s, and the dispatcher waits with no time "
                  "limit", "That any change here makes Webull faster, or bounds a read"):
        assert words in CHAIN, words
    for gone in ("`CHAIN_WALL_MARGIN_S` (10 s", "snapshot timing: requests R", "abandoned ticket (a)",
                 "`EDGE_HEADERS` (`Date`", "never more than 6 requests are inside the reader",
                 "**One corner is not proven.**"):
        assert gone not in CHAIN, f"the chain entry describes cut code again: {gone}"
    chain_source = _source("src/tbot/data/webull_chain.py")
    quotes_source = _source("src/tbot/data/webull_quotes.py")
    for name in ("CHAIN_WALL_MARGIN_S", "_drain_abandoned", "end_failure_run", "SLOW_REQUEST_S",
                 "WAIT_SLICE_S", "STALL_LAG_S", "def abandon("):
        assert name not in chain_source, f"webull_chain.py holds {name}: N4 is back, rewrite the entry"
    for name in ("EDGE_HEADERS", "end_failure_run"):
        assert name not in quotes_source, f"webull_quotes.py holds {name}: N4 is back"
    assert not (ROOT / "tests" / "test_webull_chain_read_deadline.py").exists()


def test_the_monitors_lines_were_said_to_have_changed():
    """The three lines the data-quality monitor reads, and `hot coverage`, are byte for byte as
    before. The warm priority line only gains a tail (`warm rows held H of T`)."""
    for words in ("`warm rows held H of T` at the end of the `warm priority` line",
                  "The three lines the data-quality monitor reads, and `hot coverage`, are byte for "
                  "byte as before"):
        assert words in CHAIN, words
    source = _source("src/tbot/data/webull_chain.py")
    assert "warm priority: asked %d of %d, rows held %d of %d" in source
    assert "unstamped %d, warm rows held %s of %s" in source


def test_n22_was_written_as_a_fix_of_the_readers():
    """N22 (a) records. No reader reads the columns. An unchanged-quote rule is not built."""
    for words in ("Record only.**", "**Not built, on purpose:** a rule that treats an unchanged "
                  "quote as current", "It would pass 15-minute-old copies",
                  "**No reader reads the new columns.**", "gap audit rank 4, carried to a later build",
                  "`fetched_at` is the START instant of the read that fetched the answer",
                  "`None` for a source that never says", "Unknown is not \"not carried\"",
                  "97.8% of the warm rows were frozen, against 0.14%",
                  "So 43% of that day's session rows were copies with a fresh `ingest_ts`",
                  "the end-of-day review and the loop report of the first night are labelled "
                  "provisional"):
        assert words in CHAIN, words


def test_p3_and_n5_numbers_were_written_without_their_model_label():
    for words in ("`WARM_PRIORITY_BATCHES` was 3 and is 4", "4 go to the priority window",
                  "median 90th-percentile age of 487 s against R9's 300 s",
                  "42% of the reads asked no priority symbol at all",
                  "(722 s to 662 s, still more than twice R9's 300 s)", "(0.66 to 0.54)",
                  "a missing strike, not a stale one", "Q5, more warm requests per read, is not built",
                  "`SelectionBand.priority_max_ask`", "$12.50", "(unknown is not dear)",
                  "It changes the ORDER only. It sends no new request, and it never prices a trade or "
                  "an exit",
                  "`test_the_cost_cap_was_read_from_the_wrong_key` pins it", "a model fitted to one day", "**Not claimed.** That any change here "
                  "makes Webull faster, or bounds a read",
                  "`last_cycle_stats[\"prio_dear\"]` says how many rows P3 moved. It is not logged",
                  "That data arrives all day: his 14:06:50 ET question has the answer no"):
        assert words in CHAIN, words


def test_the_nine_b_entry_was_rewritten_to_say_four():
    """The 18 Nov entry keeps its own words (3 of the 6 batches) and gains a dated pointer."""
    assert "*Amended 20 Nov 2026 (N5 and N23 P3; the entry \"Webull chain, 20 Nov 2026\" below).*" \
        in NINE_B
    assert "`WARM_PRIORITY_BATCHES` is 4, not 3" in NINE_B
    assert "`WARM_PRIORITY_BATCHES` (3)" in NINE_B
    assert "The text above stays as the record of 18 Nov" in NINE_B


def test_the_rollbacks_were_written_as_settings_rows_when_they_are_branches():
    """Chain, watcher and loop have no row: the rollback is the branch. The Sell has one row, to SET."""
    for name in ("chain", "watcher", "loop"):
        assert "No settings row" in ENTRIES[name] or "No settings row exists" in ENTRIES[name], name
        assert "the rollback is the branch" in ENTRIES[name], name
    assert "N5 alone is one constant: set `WARM_PRIORITY_BATCHES` back to 3, then restart" in CHAIN
    assert "P3 alone is one key: remove `priority_max_ask` from the `app.py` hunk, then restart" \
        in CHAIN
    assert "Both are a code change and a restart, not a settings row" in CHAIN
    for words in ("`git revert --no-commit` with ALL the commits of the item",
                  "N3b only: `378b777b ccaa4c5c 59675ed8` (clean)",
                  "N3b and N13: `2c7dc0cc 378b777b ccaa4c5c 59675ed8 97bf95c9` (clean, 15 files)",
                  "`git revert 59675ed8` alone CONFLICTS",
                  "not on the join head"):
        assert words in WATCHER, words
    assert "N3b alone reverts cleanly" not in WATCHER
    assert "`bars_deadline_s=None` is NOT the full rollback of N3" in WATCHER
    assert "The `room_s` skip belongs to N3a and survives it" in WATCHER
    assert "N2 and N3a are one commit on the group's branch (`ffc08df8`) and revert on their own" \
        in LOOP
    assert "**Rollback needs no deploy and is one row to SET, not clear:** " \
           "`manual_close_fast_lane` false (or `TBOT_MANUAL_CLOSE_FAST_LANE=false`), then a restart" \
        in SELL
    assert "`MANUAL_CLOSE_FAST_LANE_ROLLBACK` keeps a `False` row through a bare `config_sync " \
           "--apply`" in SELL
    assert "**What the row does not undo:**" in SELL
    assert "with ONE exception, the `MANUAL SALE` finding" in SELL


def test_the_sell_switch_was_not_the_one_the_entry_names():
    """Paper default True, prod pinned False at every door, a False row kept through a bare
    `config_sync --apply`. G-exit is on this tree, so this runs before the join."""
    key = "manual_close_fast_lane"
    assert cfg.DEFAULTS[key] is True
    assert {key: False} == cfg.MANUAL_CLOSE_FAST_LANE_PINNED
    assert {key: False} == cfg.MANUAL_CLOSE_FAST_LANE_ROLLBACK
    assert cfg.load_config(env={})[key] is True
    for env in ({"TBOT_PROFILE": "prod"}, {"TBOT_PROFILE": "prod", "TBOT_MANUAL_CLOSE_FAST_LANE": "true"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}):
        assert cfg.load_config(env=env)[key] is False, env
    paper = cfg.load_config(env={})
    for odd in (True, 1, "true", None):
        assert cfg.enforce_profile({**paper, key: odd}, {"TBOT_PROFILE": "prod"})[key] is False, odd
    for words in ("`MANUAL_CLOSE_FAST_LANE_PINNED` holds it `False` on a prod profile",
                  "at every door: the environment, the settings table and `enforce_profile` called "
                  "again", "judged with `is not`", "three locks",
                  "**Paper only, and enforced.** `manual_close_fast_lane` is `True` on paper",
                  "the switch is pinned off on prod", "It is refused off the paper profile"):
        assert words in SELL, words


def test_the_sell_entry_named_a_symbol_or_a_bound_the_engine_does_not_have():
    from tbot import engine
    from tbot.risk.exits import MUST_FILL_REASONS, ExitRules

    assert hasattr(engine.Engine, "run_requested_exits") and hasattr(engine.Engine, "_lane_stale_why")
    assert hasattr(engine.Engine, "_read_is_two_sided") and hasattr(engine, "ExitResult")
    assert hasattr(engine, "ManualAttempt")
    assert ExitRules().trail_max_quote_age_s == 30.0
    assert "operator_manual" not in MUST_FILL_REASONS and "OPERATOR_MANUAL" not in MUST_FILL_REASONS
    for words in ("`Engine.run_requested_exits(now, occ_symbols)` is an exit-only pass",
                  "**No fresh read, no order from the pass:**",
                  "the exits' `trail_max_quote_age_s`", "(`Engine._lane_stale_why`)",
                  "`_read_is_two_sided`: a finite bid above zero and an ask at or above it",
                  "**The first build was wrong here.**",
                  "`test_a_read_aged_between_the_loop_head_and_the_decision_was_sold_on`",
                  "`OPERATOR_MANUAL` is still not a must-fill reason",
                  "the first pass is refused for want of a reconcile, and the first cycle sells",
                  "This amends HELD-WATCH-ACT's \"every other strategy's lot ... is untouched\""):
        assert words in SELL, words


def test_the_sell_entry_hid_its_known_limits():
    """The limits the reviewers and the verifier found and the build did not change."""
    for words in ("**The one stale-priced Sell path that remains**", "finding E7, and the verifier's first note",
                  "It is a decision for him, not a defect, and he has not acknowledged it",
                  "(E6)", "(E8)", "(E10)", "(E12)", "(E13)", "(E15)",
                  "is drawn for every engine",
                  "and adapter text that means an order may exist",
                  "and not for a plain refusal (G-page commit `3fc83bac`",
                  "**A pass in the gap is not a cycle.**",
                  "typically 5 to 7 s (the brief's estimate), at the worst about 16 s",
                  "It is not \"an indexed read\": the query plan says SCAN",
                  "Its cost is not measured on the live host",
                  "A 429 on the pass's read opens the shared breaker for 900 s",
                  "**Not built.** Slice 2", "**Not claimed:** that the Sell is \"instant\"",
                  "**After a lane pass, the resolve and the second pickup wait for the shared write "
                  "lock with no bound**", "(the loop verifier's note N-1)",
                  "measured +1.6 to +4.5 s with a 10 s hold",
                  "The baseline cycle's own pre-tick pickup of the request table has the same "
                  "unbounded wait", "Carried to Friday as plan row F-L1b",
                  "**The 8 s room rule bounds a slow pass but does not remove it** (the loop "
                  "verifier's note N-2)", "can still end up to about 8 s past the deadline",
                  "The result of the plan's join verifier (B16v) is not part of this entry",
                  "the independent verifiers' reports for the exit part (at `b2595f89`) and for the "
                  "loop part both read VERIFIED WITH NOTES"):
        assert words in SELL, words
    assert "has not run as this is written" not in SELL


def test_the_watcher_entry_said_spy_and_qqq_were_traded():
    for words in ("They never traded", "No order for them ever existed",
                  "N13 is phase 2, in code, applied at the single go-live",
                  "`WATCHED_SYMBOLS` is `(\"TSLA\",)` and `SHADOW_SYMBOLS` is `()`",
                  "`SHADOW_BARS_CATEGORIES` in `src/tbot/data/webull_quotes.py` becomes "
                  "`(\"US_STOCK\",)`", "N14 (the dead pyth source) has no entry here",
                  "**Known limits.** N3b abandons the WAIT, not the thread",
                  "That removing SPY and QQQ fixes the missed cycles: in 3 of the 5 gaps of 18 Nov "
                  "the watcher was not the slow step",
                  "there was no HTTP 429 on 17, 18 or 19 Nov",
                  "`MACD_RSI_WATCH_PINNED` holds `macd_rsi_watch_enabled` false on a prod profile",
                  "`watcher_allowed` refuses a prod profile and any real-money credentials",
                  "**The deadline is 15 s, never 8 s.**",
                  "After N13 every request the watcher sends is for more than 200 bars (1,200 for "
                  "the history, 400 for each look), so the 15 s deadline applies to all of them",
                  "the 8 s base is never the deadline in production",
                  "the verifier measured a hung request holding a cycle 15.02 s",
                  "With `room_s` the wait is the smaller of 15 s and `room_s` less 1 s",
                  "the guard test `test_the_watcher_lane_asked_for_an_etf_category` no longer skips: "
                  "it fails if `US_ETF` returns"):
        assert words in WATCHER, words
    for stale in ("`WATCHER_BARS_DEADLINE_S` is 8 s", "waits on an event for 8 s", "a request waits 8 s",
                  "FIRST and N13"):
        assert stale not in WATCHER, f"the watcher entry says {stale!r} again"
    assert cfg.MACD_RSI_WATCH_PINNED == {"macd_rsi_watch_enabled": False}


def test_the_loop_entry_said_the_budget_could_skip_a_step_that_must_run():
    for words in ("**What is never skipped (class A):**", "No reconcile, held read, kill switch, "
                  "drawdown reading, ledger write or history write is behind the budget",
                  "**Forced means one bounded attempt, not catch-up:**",
                  "the worst case stays \"the budget plus one statement\", so this is not a hard bound",
                  "`mirror_status.behind_rows` shows it (local disk is primary)",
                  "**A consequence, said plainly.**", "now read a resolution about one cycle",
                  "writes ONE WARNING that starts `cycle_late:`", "BOTH clocks (wall and monotonic)",
                  "A normal cycle writes nothing", "That N2 and N3a remove every late cycle. They "
                  "bound the known paths", "N2's duration line does not see a gap pass"):
        assert words in LOOP, words


@needs("G-chain")
def test_the_chain_constants_were_not_the_ones_the_entry_names():
    """Read from the source text: tests/conftest.py sets CHAIN_CONCURRENCY to 1 at run time for
    every test that does not ask for the real value. Only what joined is named: N5, N22 (a), P3."""
    from tbot.data.chain import OptionQuote
    from tbot.storage.option_book import SCHEMA

    source = _source("src/tbot/data/webull_chain.py")
    # 26 Nov 2026 (R1 step 1): the 4/2 split of N5 is `WARM_PRIORITY_FALLBACK = 4` now (a read not known to be clean); a clean read
    # reserves 7 of 9 (`WARM_PRIORITY_BATCHES = 7`).
    for line in ("WARM_PRIORITY_FALLBACK = 4", "WARM_PRIORITY_BATCHES = 7", "CHAIN_CONCURRENCY = 6", "WARM_MAX_AGE_S = 900.0"):
        assert re.search(rf"^{re.escape(line)}$", source, re.M), line
    # N22 (a) added `fetched_at` and `carried` as the last two columns of the option-book schema. Wave 2 of the
    # 21 Nov 2026 build (W2-SCHEMA: DATA-2 `session_phase`, `book_scope`; DATA-8 `delta_known`, `gamma_known`,
    # `theta_known`) appended five more after them, so the tail is now seven columns and the pair is no longer
    # last. The pin keeps what it guarded (the two columns exist, in this order, side by side) and names the tail
    # exactly, so a column added after `theta_known`, or one slipped between the pair, fails here (J3 of the wave-2
    # join, join fix C).
    names = [f.name for f in SCHEMA]
    assert names[-7:] == ["fetched_at", "carried", "session_phase", "book_scope",
                          "delta_known", "gamma_known", "theta_known"], names[-8:]
    assert names.index("carried") == names.index("fetched_at") + 1
    fields = OptionQuote.__dataclass_fields__
    assert fields["fetched_at"].default is None and fields["carried"].default is None
    assert re.search(r"^    priority_max_ask: float \| None = None$", source, re.M)
    for words in ("`WARM_PRIORITY_BATCHES` was 3 and is 4",
                  "`OptionQuote.fetched_at` and `OptionQuote.carried`",
                  "`carried` is `True` for a warm row copied from an earlier read",
                  "and `None` for a source that never says",
                  "so a source that never says is NULL in the book",
                  "`SelectionBand.priority_max_ask`"):
        assert words in CHAIN, words
    assert "warm_tier_size" in source and "warm_rows_held" in source and "prio_dear" in source


def test_the_priority_cap_was_not_the_one_the_entry_names():
    """`app.build` passes `long_term_max_cost_per_contract` / 100 x 1.25, in the second `**`
    expression of the `band=` call, only while `long_term_enabled` is true."""
    app_source = _source("src/tbot/app.py")
    assert '"priority_max_ask": float(config["long_term_max_cost_per_contract"])' in app_source
    assert "/ 100.0 * 1.25}" in app_source
    assert float(cfg.DEFAULTS["long_term_max_cost_per_contract"]) / 100.0 * 1.25 == 12.5
    assert "(the $1,000 cap gives $12.50)" in CHAIN


def test_every_group_the_entries_describe_is_on_this_tree():
    """The entries describe the joined build. A group left out of the join (N4 was cut inside
    G-chain: its entry says so) must be said in its entry, and this file must then be edited. With
    all four joined no code tie above is skipped."""
    assert JOINED == {"G-chain": True, "G-spy": True, "G-loop": True, "G-page": True}, JOINED


@needs("G-spy")
def test_the_watcher_constants_were_not_the_ones_the_entry_names():
    source = _source("src/tbot/shadow_learning/research/macd_rsi_watcher.py")
    assert re.search(r"^WATCHER_BARS_DEADLINE_S = 8\.0$", source, re.M)  # the base, never the deadline
    assert re.search(r"^HISTORY_DEADLINE_FACTOR = 15\.0 / 8\.0$", source, re.M)
    assert re.search(r"^MIN_REQUEST_ROOM_S = 2\.0$", source, re.M)
    compute = _source("src/tbot/shadow_learning/compute/macd_rsi_watch.py")
    assert re.search(r'^WATCHED_SYMBOLS = \("TSLA",\)$', compute, re.M)
    assert re.search(r"^SHADOW_SYMBOLS(?:: tuple\[str, \.\.\.\])? = \(\)$", compute, re.M)
    bars = _source("src/tbot/data/watch_bars.py")
    assert '"TSLA": "US_STOCK"' in bars and "class ShadowBarReader" not in bars
    assert 8.0 * (15.0 / 8.0) == 15.0
    for words in ("`HISTORY_DEADLINE_FACTOR` (15/8) lengthens the deadline of any request for more "
                  "than 200 bars to 15 s, from the base `WATCHER_BARS_DEADLINE_S` (8 s)",
                  "`MIN_REQUEST_ROOM_S` is 2 s"):
        assert words in WATCHER, words
    quotes_source = _source("src/tbot/data/webull_quotes.py")
    assert re.search(r'^SHADOW_BARS_CATEGORIES = \("US_STOCK",\)$', quotes_source, re.M)


@needs("G-loop")
def test_the_loop_constants_were_not_the_ones_the_entries_name():
    source = _source("src/tbot/app.py")
    for line, words in (
            ("TAIL_RESERVE_S = 3.0", "`TAIL_RESERVE_S` (3 s)"),
            ("TAIL_NETWORK_MIN_ROOM_S = 10.0", "`TAIL_NETWORK_MIN_ROOM_S` (10 s)"),
            ("TAIL_LOCAL_MIN_ROOM_S = 4.0", "`TAIL_LOCAL_MIN_ROOM_S` (4 s)"),
            ("TAIL_MAX_CONSECUTIVE_SKIPS = 5", "`TAIL_MAX_CONSECUTIVE_SKIPS` (5)"),
            ("TAIL_MIN_CYCLE_S = TAIL_RESERVE_S + TAIL_NETWORK_MIN_ROOM_S + 2.0", "`TAIL_MIN_CYCLE_S` (15 s)"),
            ("LATE_LINE_TOLERANCE_S = 1.0", "`LATE_LINE_TOLERANCE_S` (1 s)"),
            ("MIN_FORCED_STAGE_S = 3.0", "`max(MIN_FORCED_STAGE_S, room - 2)` (3 s at the least)"),
            ("LANE_POLL_S = 1.0", "`LANE_POLL_S` (1 s)"),
            ("LANE_MIN_GAP_S = 5.0", "`LANE_MIN_GAP_S` (5 s)"),
            ("LANE_MAX_READ_ATTEMPTS = 2", "`LANE_MAX_READ_ATTEMPTS` (2)"),
            ("LANE_MIN_ROOM_S = 8.0", "`LANE_MIN_ROOM_S` (8 s)"),
            ("LANE_LOCK_WAIT_S = 0.2", "`LANE_LOCK_WAIT_S` (0.2 s)")):
        assert re.search(rf"^{re.escape(line)}$", source, re.M), line
        assert words in LOOP or words in SELL, words
    for words in ("manual_close fast lane ON.", "manual_close fast lane OFF (", "cycle_late:",
                  "No other strategy's lot is read, except a lot with a pending Sell request",
                  "while manual_close_fast_lane is on (N16)"):
        assert words in source, words
    assert "def _gap_wait(" in source and "def _run_sell_lane(" in source
    assert "**The Sell never sets `_wake`:**" in SELL


def test_section_7_was_rewritten_instead_of_pointed():
    """The 14 Nov paragraph keeps its words (the next cycle) and gains a dated pointer. The pointer
    names no file: a path in it would have to exist before the join."""
    assert "It sells nothing itself: the bot picks the request up on its next cycle" in \
        _flat(SELL_PARAGRAPH)
    assert SELL_POINTER.startswith("*Amended 20 Nov 2026 (N16 slice 1; the entry \"The Sell button "
                                   "sells within seconds\" in section 4).*")
    for words in ("That is the 14 Nov build", "The route is the same: it queues a request and calls "
                  "no broker", "No route and no control was added",
                  "A prod profile keeps the switch off (`MANUAL_CLOSE_FAST_LANE_PINNED`)",
                  "The history above stays as written"):
        assert words in SELL_POINTER, words
    assert not re.search(r"`(?:src|tests|scripts|docs)/", SELL_POINTER)


def test_held_watch_act_still_said_no_other_strategys_lot_was_read():
    """HELD-WATCH-ACT's line that every other strategy's lot is untouched stays, and a dated
    pointer says it no longer holds for a lot with a pending Sell request."""
    assert "every other strategy's lot (the shared ladder, including its optional rungs, is " \
           "untouched" in HELD
    assert "*Amended 20 Nov 2026 (N16 slice 1, the entry \"The Sell button sells within seconds\" " \
           "below in this section).*" in HELD
    assert "a lot of ANY strategy that has a pending Sell request is read the same way: once, in " \
           "`act` mode only" in HELD


def test_an_entry_was_filed_under_the_wrong_section():
    """Three entries sit in section 2 after the 18 Nov chain entry; the Sell entry sits in section 4
    after PAPER-LOSS-HALTS-OFF; the pointer sits at the end of section 7's Sell bullet."""
    at = CLAUDE.index
    nine_b = at("- **Webull chain, 18 Nov 2026: the warm band reads")
    chain, watcher, loop = (at("- **Webull chain, 20 Nov 2026:"), at("- **MACD/RSI watcher, 20 Nov 2026:"),
                            at("- **Loop timing, 20 Nov 2026:"))
    assert at("- **Webull chain concurrency (R4)") < nine_b < chain < watcher < loop \
        < at("## 3. The model boundary")
    assert at("*Correction, 20 Nov 2026 (N4, cut).*") < nine_b
    halts = at("- **No loss-triggered halt on paper")
    sell = at("- **The Sell button sells within seconds")
    assert at("*Held-contract read at the exit stage") < at("*Amended 20 Nov 2026 (N16 slice 1, the "
                                                         "entry") < at("- **`long_term` sells every lot")
    assert halts < sell < at("- **Account state is recomputed") < at("## 5. Learning integrity")
    assert at("- **Apply, Reject and Sell, documented at last") < at("*Amended 20 Nov 2026 (N16 slice 1; "
                                                                   "the entry") < at("## 8. Honesty")


def test_an_entry_promised_profit_or_left_out_its_not_claimed_line():
    for name, entry in ENTRIES.items():
        assert "Not claimed" in entry or "**Not claimed.**" in entry, name
        assert "Rollback" in entry, name
        assert "Files: `" in entry, name
        assert "Tests named after the mistake:" in entry, name
        assert "Nothing here has run against" in entry or "Nothing has run against the vendor" in entry \
            or "no click has run against the vendor" in entry, name
        assert "15:25" not in entry, name
    assert "Any edge" in SELL and "That the join is verified" in SELL
    assert "Q13" in SELL


NEW_FILES = {
    "tests/test_chain_fetched_carried_flag.py", "tests/test_macd_rsi_watch_spy_qqq_removed.py",
    "tests/test_macd_rsi_watch_wall_deadline.py", "tests/test_cycle_tail_budget.py",
    "tests/test_cycle_step_timing_line.py", "tests/test_join_n3a_room_s.py",
    "tests/test_sell_lane_loop.py", "tests/test_the_boot_never_reported_the_manual_close_fast_lane.py",
    "tests/test_the_page_said_sending_now_with_the_fast_lane_off.py",
}


def test_the_entries_named_a_file_that_does_not_exist():
    """Every file an entry names exists on the tree, except a new test file of a group that is not
    joined yet. At the join head nothing may be missing."""
    named = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.[a-z]+)`",
                           " ".join(ENTRIES.values()) + " " + R4 + " " + NINE_B))
    assert len(named) >= 30, named
    from tests._model_layer_removed import exists_or_removed

    # 5 Dec 2026 (removal, group G1): a file an older entry names may be on the removed-names list.
    missing = sorted(p for p in named if not exists_or_removed(ROOT, p))
    assert not [p for p in missing if p not in NEW_FILES], missing
    if all(JOINED.values()):
        assert not missing, f"the join head lacks files the entries name: {missing}"
    for path in ("tests/test_manual_close_fast_lane_config.py", "tests/test_manual_close_fast_lane_engine.py",
                 "tests/test_held_read_engine.py", "tests/test_evening_20_nov_claude_md_entries.py",
                 "docs/BUILD-STATUS.md", "docs/PLAN-2026-11-19-EVENING-BUILD.md"):
        assert path in named and (ROOT / path).exists(), path


def test_the_test_names_the_entries_list_do_not_exist():
    """Each `test_...` name an entry lists is a function in a test file some entry names, once its
    group is joined. (The corpus is the named files only, not the whole suite.)"""
    text = " ".join(ENTRIES.values())
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", text))
    files = [ROOT / p for p in set(re.findall(r"`(tests/[A-Za-z0-9_./-]+\.py)`", text))]
    corpus = "\n".join(f.read_text() for f in files if f.exists())
    missing = sorted(n for n in names if f"def {n}(" not in corpus)
    if all(JOINED.values()):
        assert not missing, f"the join head lacks tests the entries name: {missing}"
    else:
        assert len(missing) < len(names), "no test the entries name exists on this tree"
