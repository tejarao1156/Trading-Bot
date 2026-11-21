"""S-C3 (gap hunt, 20 Nov 2026): stage text was cut at 400 characters and 72% of the drive's notes (259 of 361
cycles on 20 Nov; 227 of 335 on 19 Nov) read "unknown, text clipped" in the review. The log's own sentences
run to 685 characters. The cut is one value, named once (``tbot.storage.shadow.REFUSAL_DETAIL_CHARS``), read by
``app.py`` (hunk H5, written by this group, applied by the integrator) and by the review."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from tbot.research import eod_review as er
from tbot.storage import shadow as storage_shadow
from tests.eod_review_fixture import OPEN

# A drive note of 20 Nov 15:28 ET, whole, copied from the bot's own log line (the log line is the full
# sentence, the ledger kept 400 characters of it). The first 44 characters of the log line are the
# timestamp and level, not the note.
LONG_NOTE = (
    "opening drive -6.47% from the open: -6.47% from the 370.22 open clears +/-0.15% on a webull 1m bar 1.3 "
    "minutes old; chart gate (record only, not enforced) would have vetoed this down move; the drive goes ahead "
    "(5m webull, 383 closed bars, newest 15:20 closed 3.3 min ago): (a) the MACD histogram is +0.029 (previous "
    "+0.059), not below zero, and the opening drive's 0.19 is below the 0.33 threshold this desk is acting at "
    "(opening_drive: lower bound 18.6% does not clear the 50.0% base rate over the same windows -- this is the "
    "market, not the rule)")
LEGACY_LIMIT = 400
LONGEST_LOGGED_NOTE = 685                  # the longest drive sentence in the log of 18 to 20 Nov 2026


def _rej(minute: int, detail: str) -> er.Rejection:
    return er.Rejection(OPEN + dt.timedelta(minutes=minute), "NO_CANDIDATE", detail, None)


def test_a_stage_note_was_cut_at_400_characters():
    assert len(LONG_NOTE) > LEGACY_LIMIT, "the premise: a real note is longer than the old cut"
    limit = storage_shadow.REFUSAL_DETAIL_CHARS
    assert limit > LONGEST_LOGGED_NOTE and limit > len(LONG_NOTE)
    # the ledger of the new code keeps the whole sentence, and the review reads its stage
    assert er.classify_drive(LONG_NOTE[:limit]) == ("refused_confidence", True)
    funnel = er.build_funnels([_rej(i, LONG_NOTE[:limit]) for i in range(3)], [], {})["opening_drive"]
    assert funnel.stages == {"refused_confidence": 3} and funnel.not_read == 0
    # a note with no refusal clause and a length of 600 is NOT called clipped when the ledger keeps 1,000
    fired = "opening drive -6.47% from the open: -6.47% clears +/-0.15%; " + "x" * 540
    assert LEGACY_LIMIT < len(fired) < limit
    assert er.classify_drive(fired) == ("fired_no_refusal_text", True)


def test_the_review_still_reads_a_row_cut_at_the_old_limit_as_clipped():
    """Every ledger written before the raise holds notes of exactly 400 characters: they stay unknown."""
    old = LONG_NOTE[:LEGACY_LIMIT]
    assert er.classify_drive(old) == (er.UNKNOWN_CLIPPED, False)
    assert er.is_clipped(old) and er.is_clipped("y" * LEGACY_LIMIT)
    new_cut = ("opening drive -6.47% from the open: -6.47% clears +/-0.15%; " + "z" * 2000)[:er.CLIP_LIMIT]
    assert er.classify_drive(new_cut) == (er.UNKNOWN_CLIPPED, False)
    assert not er.is_clipped("w" * (LEGACY_LIMIT - 1)) and not er.is_clipped("w" * (LEGACY_LIMIT + 1))


def test_the_review_and_the_ledger_name_the_clip_once():
    assert er.CLIP_LIMIT == storage_shadow.REFUSAL_DETAIL_CHARS
    assert er.LEGACY_CLIP_LIMIT == LEGACY_LIMIT
    source = Path(er.__file__).read_text()
    assert not re.search(r"^CLIP_LIMIT = \d", source, re.M), "the review typed its own number"


def test_the_app_reads_the_one_refusal_clip_value():
    """Hunk H5 (INTEGRATOR-HUNKS.md): ``app._REFUSAL_DETAIL_CHARS`` is the shared constant, not a second
    literal. Expected RED in the G3 worktree until the integrator applies H5 after G2's merge."""
    from tbot import app

    assert app._REFUSAL_DETAIL_CHARS == storage_shadow.REFUSAL_DETAIL_CHARS
