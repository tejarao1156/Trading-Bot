"""Fix round for group G1 PAGE (REVIEW.md, 21 Nov 2026): findings P1 to P14.

Each test is named after the mistake. A text another module writes is taken from the module that writes it
(called, or read off its source with `ast`), never typed here (docs/LESSONS.md, 20 Nov).
"""
import ast
import datetime as dt
import re
from pathlib import Path

import pytest

from tbot.risk.exits import should_exit
from tests.p21_exit_texts import (
    ENGINE,
    NOW,
    OPENED,
)
from tests.p21_exit_texts import (
    blocked_openings as _blocked_openings,
)
from tests.p21_exit_texts import (
    giveback_waiting_note as _giveback_waiting_note,
)
from tests.p21_exit_texts import (
    healthy_hold as _healthy_hold,
)
from tests.p21_exit_texts import (
    held_read_suffix as _held_read_suffix,
)
from tests.p21_exit_texts import (
    source_texts as _texts,
)
from tests.page_harness import js, run_page
from tests.test_p21_page_honesty import _draw_positions, _held_row

ROOT = Path(__file__).resolve().parents[1]
LTE = ROOT / "src" / "tbot" / "paper_trading" / "risk" / "long_term_exits.py"


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ============================================================ P1: UIS-5 matched the engine's success words
def _alerts(tmp_path, pos, *, market_open=True):
    return _run(tmp_path, f"""
const D={{st:{{market_open:{js(market_open)}, run_state:"live", live:true}}, dd:{{available:true}},
         wb:{{halted:false}}, mk:{{available:true}}, pos:{js(pos)}}};
__out=globalAlerts(D).filter(a=>a.head==="A HELD LOT CANNOT BE SOLD NOW").map(a=>a.text);
""")


def _warning_rows(html: str) -> list[str]:
    return re.findall(r'<tr class="bs-HELD"><td colspan="9"[^>]*>.*?</td></tr>', html, re.S)


def test_a_lot_priced_off_a_working_held_read_raised_the_cannot_be_sold_alert(tmp_path):
    """`engine.py` writes ` | priced off webull held read 7s measured` after the lot's own words when the in-cycle
    held read WORKED. The page matched `held read` (case-insensitively) and said "A HELD LOT CANNOT BE SOLD NOW"."""
    suffix = _held_read_suffix()
    assert "held read" in suffix and suffix.startswith(" | priced off "), suffix
    detail = _healthy_hold() + suffix
    row = _held_row(exit_reason="hold", exit_detail=detail)
    html = _draw_positions(tmp_path, [row])
    assert not _warning_rows(html), "a lot priced off a working held read got a warning row"
    assert _alerts(tmp_path, [row]) == [], "a lot priced off a working held read raised the strip item"


def test_a_giveback_waiting_note_on_a_shared_ladder_lot_was_called_unsellable(tmp_path):
    """The give-back rung writes `giveback: waiting for a fresh printed bid (no fresh printed bid this cycle)` after
    the lot's own words. The stop of a shared-ladder lot can still fire off the book, so it is not "cannot be sold"."""
    note = _giveback_waiting_note()
    assert "no fresh printed bid" in note, note
    ladder = should_exit(now=NOW, entry_price=1.0, mark=1.0, opened_at=OPENED, expiry=dt.date(2026, 10, 30),
                         sellable=1.0, printed_bid=1.0, quote_age_s=5.0)
    assert str(ladder.reason) == "hold"
    for own in (ladder.detail, _healthy_hold()):
        row = _held_row(exit_reason="hold", exit_detail=own + " | " + note + _held_read_suffix())
        assert not _warning_rows(_draw_positions(tmp_path, [row])), own
        assert _alerts(tmp_path, [row]) == [], own


@pytest.mark.parametrize("which", ["event flatten", "max hold", "same-day sale", "plain"])
def test_a_blocked_opening_the_long_term_rules_write_was_not_flagged(tmp_path, which):
    """The converse: each opening `decide` writes for a lot it cannot sell raises the row line and the strip item,
    with or without the engine's tails behind it."""
    own = _blocked_openings()[which]
    assert "no fresh printed bid" in own
    for tail in ("", " | " + _giveback_waiting_note(), _held_read_suffix()):
        row = _held_row(exit_reason="hold", exit_detail=own + tail)
        words = _warning_rows(_draw_positions(tmp_path, [row]))
        assert len(words) == 1 and own in words[0].replace("&amp;", "&"), (which, tail, words)
        alerts = _alerts(tmp_path, [row])
        assert len(alerts) == 1 and own in alerts[0], (which, tail, alerts)
    assert _alerts(tmp_path, [row], market_open=False) == [], "after the close no quote is fresh: not an alert"


def test_a_blocked_opening_was_added_to_long_term_exits_and_the_page_never_learned_it():
    """The four openings above are every place `decide` writes "no fresh printed bid". A fifth must fail here, so
    that the page's list of openings (`EXIT_BLOCKED_OPENINGS`) is extended with it."""
    tree = ast.parse(LTE.read_text(encoding="utf-8"))
    decide = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "decide")
    sites = []
    for node in ast.walk(decide):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if "no fresh printed bid" in text and node is not decide.body[0].value:
            sites.append(text)
    # a JoinedStr's parts are also Constants of their own: count only the whole strings
    whole = [t for t in sites if len(t) > len("no fresh printed bid")]
    assert len(set(whole)) >= 3 and len(_blocked_openings()) == 4, (len(whole), whole)


def test_the_page_matched_words_that_are_cycle_findings_not_exit_detail(tmp_path):
    """`EXIT NOT SENT`, `EXIT NOT FILLING`, `HELD READ:` and `nothing to sell on` are cycle FINDINGS
    (`result.errors`), never `exit_detail`; the page's pattern had alternatives for them that could only fire on
    the engine's success words. The reasons the engine really writes to `last_exit_look` still raise it."""
    findings = [t for t in _texts(ENGINE) if t.startswith(("EXIT NOT SENT", "EXIT NOT FILLING"))]
    assert findings, "engine.py no longer writes those findings; re-read this test"
    row = _held_row(exit_reason="hold", exit_detail=findings[0] + " | held read nothing to sell on")
    assert not _warning_rows(_draw_positions(tmp_path, [row]))
    reasons = {t for t in _texts(ENGINE) if t in ("VENUE MISMATCH", "BOOK SHORT")}
    assert reasons == {"VENUE MISMATCH", "BOOK SHORT"}, reasons
    for reason in sorted(reasons):
        flagged = _held_row(exit_reason=reason, exit_detail="the book and the venue disagree")
        assert len(_warning_rows(_draw_positions(tmp_path, [flagged]))) == 1, reason
        assert len(_alerts(tmp_path, [flagged])) == 1, reason
