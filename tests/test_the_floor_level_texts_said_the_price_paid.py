"""Four texts that said the profit floor sells "when a fresh printed bid returns to the price paid" (E2 fix round, 25 Nov 2026).

With the settings row ``long_term_profit_floor_level`` 0.05 the floor sells an armed lot at the first later fresh printed bid at or under
its price paid PLUS the level (the built-in level is 0.0, the price paid itself). The review of E2 found that the rule loop's gate table
(its notes reach the labels of a result row), the seed notes, the pre-registration note of the long-term arms and the rehearsal's S6
label still said the lot is sold when the bid returns to the price paid, which is true at level 0.0 only. Each test is named after the
mistake and reads the text, not the behaviour; none of the files read here is sealed or hashed (the seed JSON files and the pin files are,
and they are not read).
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOTES = ROOT / "rules" / "seed" / "NOTES.md"
PREREG = ROOT / "docs" / "research" / "long-term-arms-preregistration-2026-11-24.md"
WORLD = ROOT / "scripts" / "rehearsal" / "half_day_world.py"
KEY = "long_term_profit_floor_level"
OLD_WORDS = ("returns to the price paid", "back at cost", "bid back at the price paid. Before")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_gate_table_said_the_floor_sells_when_the_bid_returns_to_the_price_paid():
    """``interpret.GATE_TABLES["long_term"]``: the note of the dropped floor row says the level by its key and not as the price paid."""
    from tbot.shadow_learning.rules import interpret

    row = {g.gate: g for g in interpret.GATE_TABLES["long_term"]}["profit floor and its pause"]
    assert row.status == "dropped"
    note = _flat(row.note)
    assert "returns to the price paid" not in note, note
    assert KEY in note and "price paid plus" in note, note
    assert "no floor memory" in note and "15 trading minutes" in note, "the rest of the row's meaning is kept"


def test_the_seed_notes_said_the_floor_sells_at_the_price_paid():
    text = _flat(NOTES.read_text(encoding="utf-8"))
    assert "returns to the price paid" not in text
    sentence = text[text.index("`long_term@base` has no profit floor"):][:900]
    assert KEY in sentence and "price paid plus" in sentence, sentence
    assert "the rule format has no such rung and the replay keeps no floor memory" in sentence, "what the note says about the control is kept"


def test_the_pre_registration_said_the_floor_sells_at_the_price_paid():
    """Every place of the note that describes the live floor says the level by its key: section 2 (twice) and the ``@floor_ride`` bullet."""
    text = _flat(PREREG.read_text(encoding="utf-8"))
    assert "returns to the price paid" not in text
    assert "sells exactly such lots at about the price paid" not in text
    assert text.count(KEY) >= 3, text.count(KEY)
    for anchor in ("**The control has no profit floor, and it is not the whole live exit.**",
                   "The live floor (arm +10%, sell at the first fresh printed bid at or under the price paid plus `" + KEY + "`)",
                   "The live floor (arm +10%, sell at the first fresh printed bid at or under the price paid plus `" + KEY + "`, reason "):
        assert anchor in text, anchor


def test_the_rehearsal_label_said_the_bid_was_back_at_cost():
    """S6's scene bid IS the price paid, which is at or under the floor level whether the level is 0.0 or the row 0.05: the label and
    the docstring say what the scene does and that the level does not matter to it, not that the floor sells only at cost."""
    text = WORLD.read_text(encoding="utf-8")
    assert "bid back at cost" not in text, "the label still says the floor sells at cost"
    label = re.search(r'Stage\("S6", "([^"]+)"', text).group(1)
    assert "floor level" in label and "price paid" in label, label
    doc = _flat(text[text.index("def stage_floor_label"):text.index("def stage_floor_pause")])
    assert "the bid back at the price paid" not in doc, doc
    assert "at or under the floor level" in doc and KEY in doc, doc


def test_no_floor_text_of_this_round_kept_the_old_words():
    """One sweep over the four files, so a fifth copy of the old sentence in any of them fails here."""
    from tbot.shadow_learning.rules import interpret

    texts = {"NOTES.md": NOTES.read_text(encoding="utf-8"), "pre-registration": PREREG.read_text(encoding="utf-8"),
             "half_day_world.py": WORLD.read_text(encoding="utf-8"),
             "interpret.py": pathlib.Path(interpret.__file__).read_text(encoding="utf-8")}
    for name, text in texts.items():
        flat = _flat(text)
        for old in OLD_WORDS:
            assert old not in flat, f"{name}: {old!r}"
